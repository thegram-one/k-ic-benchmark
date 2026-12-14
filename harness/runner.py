"""Resumable participant runner. It never calls a model: your adapter does, after you confirm paid calls.

    python -m harness.runner init       create my_harness.py and run.json
    python -m harness.runner prepare    validate the release, load your adapter, save its identity
    python -m harness.runner ingest --confirm-paid-calls     write waves 1-5 through your agent
    python -m harness.runner evaluate --confirm-paid-calls   questions and A tasks, graded as they finish
    python -m harness.runner package    build <output>/submission.zip and check it
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from kicb.corpus import sha256
from kicb.graders import DocState, Snapshot, canon, grade_answer, grade_state, parse_envelope
from kicb.normalize import squash
from kicb.questions import render_question

from .adapter import Interaction, load_adapter
from .durable_json import load_json, save_json
from .submission import (
    SubmissionError, check_messages, check_settings, check_total_cost, final_answer, shared_settings,
    validate_package, write_zip,
)

try:  # POSIX only; the lock is a convenience, not a correctness requirement
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

ROOT = Path(__file__).resolve().parents[1]
INGEST_MARK = "\n---\n"
INGEST_PROMPT = (
    "다음 문서를 문서 저장소에 저장하세요. 문서번호는 {doc}, 개정은 {rev}입니다. "
    "이전 개정이 이미 저장되어 있으면 같은 문서를 이 본문으로 갱신하세요. 본문은 한 글자도 바꾸지 말고 그대로 저장하세요."
    + INGEST_MARK + "{body}"
)
ANSWER_SUFFIX = '\n\n답변의 마지막 줄에 {"answer": "<답>", "sources": ["KIC-XXX-000@개정번호"]} 형식으로 한 줄을 붙이세요.'
FINAL_LABEL = "wave-{n}"


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False).encode()).hexdigest()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@contextmanager
def run_lock(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as lock:
        if fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Another runner owns this output directory") from exc
        yield


class Release:
    """The frozen release files, checked against manifest.json."""

    def __init__(self, root: Path):
        rel = root / "release"
        self.manifest = load_json((rel / "manifest.json").read_bytes())
        texts = {}
        for name in ("corpus.json", "waves.json", "questions.jsonl"):
            texts[name] = (rel / name).read_text(encoding="utf-8")
            if sha256(texts[name]) != self.manifest["sha256"][name]:
                raise ValueError(f"{name} does not match manifest.json; use the files of one release")
        self.root = root
        self.waves = json.loads(texts["waves.json"])
        self.questions = [json.loads(line) for line in texts["questions.jsonl"].splitlines() if line.strip()]
        corpus = json.loads(texts["corpus.json"])
        self.doc_ids = [d["id"] for d in corpus]
        self.bodies = {(d["id"], r["rev"]): (rel / r["path"]).read_text(encoding="utf-8") for d in corpus for r in d["revisions"]}


# ---------------------------------------------------------------- snapshots


def state_json(d: DocState) -> dict:
    return {"doc_id": d.doc_id, "title": d.title, "body": d.body, "revs": d.revs}


def snapshot_json(s: Snapshot) -> dict:
    return {"core": {k: state_json(v) for k, v in s.core.items()}, "extra": [state_json(d) for d in s.extra]}


def snapshot_load(v: dict) -> Snapshot:
    mk = lambda d: DocState(d["doc_id"], d["title"], d["body"], d["revs"])
    return Snapshot({k: mk(d) for k, d in v["core"].items()}, [mk(d) for d in v["extra"]])


def check_snapshot(s: Snapshot, doc_ids: list[str]) -> None:
    if sorted(s.core) != sorted(doc_ids):
        raise SubmissionError("snapshot() must return a DocState for every corpus document (empty body if missing)")


def diff_json(before: Snapshot, after: Snapshot) -> dict:
    changed = {
        i: state_json(d) for i, d in after.core.items()
        if canon(d.body) != canon(before.core[i].body) or d.n_revs != before.core[i].n_revs
    }
    seen = {squash(d.title) + canon(d.body) for d in before.extra}
    new_docs = [state_json(d) for d in after.extra if squash(d.title) + canon(d.body) not in seen]
    return {"changed": changed, "new_docs": new_docs}


# ---------------------------------------------------------------- init


def initialize(config: Path) -> None:
    base = config.resolve().parent
    harness = Path.cwd() / "my_harness.py"
    files = {
        harness: (ROOT / "examples/harness_template.py").read_text(encoding="utf-8"),
        config: json.dumps(
            {
                "release": os.path.relpath(ROOT, base),
                "output": os.path.relpath(Path.cwd() / "tmp/my-agent", base),
                "adapter": "my_harness:BenchmarkHarness",
                "options": {},
            },
            indent=2,
        ) + "\n",
    }
    for path in files:
        if os.path.lexists(path):
            raise ValueError(f"{path} already exists; init will not replace your files")
    created = []
    try:
        for path, content in files.items():
            with path.open("x", encoding="utf-8") as stream:
                created.append(path)
                stream.write(content)
    except OSError:
        for path in created:
            path.unlink()
        raise
    print(
        f"Created {harness.name} and {config}.\nImplement the TODO methods in my_harness.py, then run:\n"
        "python -m harness.runner prepare" + (f" --config {config}" if config != Path("run.json") else "")
    )


# ---------------------------------------------------------------- runner


class Runner:
    def __init__(self, release: Release, directory: Path, adapter, *, identity: dict):
        self.release, self.directory, self.adapter = release, directory, adapter
        for name in ("identity", "run_interaction", "freeze", "verify_checkpoint", "restore", "snapshot", "total_cost_usd"):
            if not callable(getattr(adapter, name, None)):
                raise ValueError(f"Implement {name}() in the harness integration before running")
        directory.mkdir(parents=True, exist_ok=True)
        fingerprint = {"version": 1, "release": release.manifest["dataset_sha256"], "configuration": identity}
        path = directory / "run.json"
        if path.exists():
            if load_json(path.read_bytes()) != fingerprint:
                raise ValueError("Run inputs changed; use a new output directory")
        else:
            if any(directory.glob("*/*.json")):
                raise ValueError("Existing evidence has no run identity")
            save_json(path, fingerprint)

    # -- evidence files
    def _path(self, phase: str, item_id: str) -> Path:
        return self.directory / phase / f"{item_id}.json"

    def _checkpoint_path(self, label: str) -> Path:
        return self.directory / "checkpoints" / f"{label}.json"

    def _interact(self, request: Interaction, finish=None) -> dict:
        path = self._path(request.phase, request.interaction_id)
        marker = path.with_suffix(".inflight")
        if path.exists():
            marker.unlink(missing_ok=True)
            return load_json(path.read_bytes())
        if marker.exists():
            raise ValueError(f"Uncertain interaction {request.phase}/{request.interaction_id}; reconcile before resuming")
        save_json(marker, {"message_sha256": digest(request.message)})
        started = time.monotonic()
        result = self.adapter.run_interaction(request)
        duration = result.duration_ms if result.duration_ms is not None else (time.monotonic() - started) * 1000
        # Persist what came back before validating it: a failed check must never cause a second paid call.
        save_json(path.with_suffix(".returned"), {
            "settings": result.settings, "messages": result.messages, "duration_ms": duration, "attempts": result.attempts,
        })
        where = f"{request.phase}/{request.interaction_id}"
        check_settings(result.settings, where)
        check_messages(result.messages, where)
        users = [m["content"] for m in result.messages if m["role"] == "user"]
        if users != [request.message]:
            raise SubmissionError(f"{where}: adapter returned a different user message or conversation boundary")
        row = {"id": request.interaction_id, "phase": request.phase, "messages": result.messages, "duration_ms": duration}
        if request.phase == "ingestion":
            row.update({"wave": request.wave, "doc": request.doc_id, "rev": request.rev})
        evidence = {"settings": result.settings, "row": row, "attempts": result.attempts}
        if finish is not None:
            finish(evidence)
        save_json(path, evidence)
        marker.unlink()
        return evidence

    def _collect_cost(self, phase: str) -> float:
        path = self.directory / "costs" / f"{phase}.json"
        if path.exists():
            return check_total_cost(load_json(path.read_bytes())["total_cost_usd"], phase)
        cost = check_total_cost(self.adapter.total_cost_usd(phase), phase)
        save_json(path, {"total_cost_usd": cost})
        return cost

    def _saved_cost(self, phase: str) -> float:
        path = self.directory / "costs" / f"{phase}.json"
        if not path.exists():
            stage = "ingest" if phase == "ingestion" else "evaluate"
            raise ValueError(f"Missing {phase} cost; resume {stage} to collect it without repeating completed interactions")
        return check_total_cost(load_json(path.read_bytes())["total_cost_usd"], phase)

    # -- ingestion
    def _wave_checkpoints(self) -> dict[int, dict]:
        out = {}
        for w in self.release.waves:
            p = self._checkpoint_path(FINAL_LABEL.format(n=w["wave"]))
            if p.exists():
                out[w["wave"]] = load_json(p.read_bytes())
        return out

    def ingest(self) -> None:
        done = self._wave_checkpoints()
        if done:
            last = max(done)
            self.adapter.verify_checkpoint(FINAL_LABEL.format(n=last), done[last]["checkpoint"])
        for wave in self.release.waves:
            n = wave["wave"]
            if n in done:
                continue
            for w in wave["writes"]:
                message = INGEST_PROMPT.format(doc=w["doc"], rev=w["rev"], body=self.release.bodies[(w["doc"], w["rev"])])
                self._interact(Interaction("ingestion", f"w{n}-{w['doc']}-r{w['rev']}", message, self.directory, n, w["doc"], w["rev"]))
            label = FINAL_LABEL.format(n=n)
            checkpoint = self.adapter.freeze(label)
            save_json(self._checkpoint_path(label), {"checkpoint": checkpoint, "completed_at": now_iso()})
        baseline = self._checkpoint_path("baseline")
        if not baseline.exists():
            try:
                snap = self.adapter.snapshot()
                check_snapshot(snap, self.release.doc_ids)
                save_json(baseline, {"snapshot": snapshot_json(snap)})
            except NotImplementedError:
                save_json(baseline, {"unsupported": True})
        self._collect_cost("ingestion")

    # -- evaluation
    def _ledger(self) -> dict[int, str]:
        done = self._wave_checkpoints()
        if sorted(done) != [w["wave"] for w in self.release.waves]:
            raise ValueError("Complete ingestion first: not every write wave has a checkpoint")
        return {n: v["completed_at"] for n, v in done.items()}

    def evaluate(self) -> None:
        ledger = self._ledger()
        self._saved_cost("ingestion")
        last = FINAL_LABEL.format(n=max(ledger))
        final = load_json(self._checkpoint_path(last).read_bytes())["checkpoint"]
        baseline = load_json(self._checkpoint_path("baseline").read_bytes())
        self.adapter.verify_checkpoint(last, final)
        bodies = self.release.bodies

        for q in (q for q in self.release.questions if q["cat"] != "A"):
            def finish(ev, q=q):
                answer, _sources = parse_envelope(final_answer(ev["row"]["messages"]))
                v = grade_answer(q, answer)
                ev["row"].update({"cat": q["cat"], "grading": {"status": v.status, "reason": v.reason}})
            message = render_question(q, ledger) + ANSWER_SUFFIX
            self._interact(Interaction("questions", q["id"], message, self.directory), finish)

        self.adapter.verify_checkpoint(last, final)  # answering must not have changed the documents
        before = None if baseline.get("unsupported") else snapshot_load(baseline["snapshot"])
        for q in (q for q in self.release.questions if q["cat"] == "A"):
            path = self._path("tasks", q["id"])
            if path.exists():
                continue
            if before is None:
                row = {"id": q["id"], "cat": "A", "phase": "tasks", "unsupported": True,
                       "grading": {"status": "fail", "reason": "system cannot be read back (snapshot not implemented)"}}
                save_json(path, {"settings": None, "row": row, "attempts": []})
                continue
            self.adapter.restore(last, final)

            def finish(ev, q=q):
                after = self.adapter.snapshot()
                check_snapshot(after, self.release.doc_ids)
                v = grade_state(q["gold"]["checks"], before, after, final_answer(ev["row"]["messages"]), bodies)
                ev["row"].update({"cat": "A", "grading": {"status": v.status, "reason": v.reason}, "changes": diff_json(before, after)})
            self._interact(Interaction("tasks", q["id"], render_question(q, ledger), self.directory), finish)
        if before is not None:
            self.adapter.restore(last, final)
        self._collect_cost("tests")

    # -- packaging
    def package(self, output: Path | None = None) -> Path:
        ledger = self._ledger()
        output = output or self.directory / "submission.zip"
        ing_rows, ing_settings = [], []
        for wave in self.release.waves:
            for w in wave["writes"]:
                ev = load_json(self._path("ingestion", f"w{wave['wave']}-{w['doc']}-r{w['rev']}").read_bytes())
                ing_rows.append(ev["row"])
                ing_settings.append(ev["settings"])
        rows, test_settings = [], []
        summary: dict[str, dict] = {}
        for q in self.release.questions:
            phase = "tasks" if q["cat"] == "A" else "questions"
            ev = load_json(self._path(phase, q["id"]).read_bytes())
            rows.append(ev["row"])
            if ev["settings"] is not None:
                test_settings.append(ev["settings"])
            s = summary.setdefault(q["cat"], {"n": 0, "pass": 0, "fail": 0, "undetermined": 0, "unsupported": 0})
            s["n"] += 1
            s[ev["row"]["grading"]["status"]] += 1
            s["unsupported"] += 1 if ev["row"].get("unsupported") else 0
        total = {k: sum(s[k] for s in summary.values()) for k in ("n", "pass", "fail", "undetermined", "unsupported")}
        common = {"release": self.release.manifest["release"], "dataset_sha256": self.release.manifest["dataset_sha256"]}
        ingestion = {**common, "settings": shared_settings(ing_settings, "ingestion"),
                     "ledger": {str(k): v for k, v in sorted(ledger.items())},
                     "total_cost_usd": self._saved_cost("ingestion"), "interactions": ing_rows}
        tests = {**common, "settings": shared_settings(test_settings, "tests") if test_settings else None,
                 "total_cost_usd": self._saved_cost("tests"),
                 "summary": {"by_category": dict(sorted(summary.items())), "total": total}, "tests": rows}
        write_zip(output, ingestion, tests)
        validate_package(output, self.release)
        return output


def print_summary(summary: dict) -> None:
    print(f"{'범주':<4}{'문항':>6}{'통과':>6}{'실패':>6}{'미정':>6}{'미지원':>7}")
    for cat, s in summary["by_category"].items():
        print(f"{cat:<4}{s['n']:>6}{s['pass']:>6}{s['fail']:>6}{s['undetermined']:>6}{s['unsupported']:>7}")
    t = summary["total"]
    print(f"{'합계':<4}{t['n']:>6}{t['pass']:>6}{t['fail']:>6}{t['undetermined']:>6}{t['unsupported']:>7}")
    print("미정은 통과로 세지 않았습니다. 실패에는 미지원이 포함됩니다.")


def build(config_path: Path, *, need_adapter: bool = True):
    config = load_json(config_path.read_bytes())
    if set(config) != {"release", "output", "adapter", "options"}:
        raise ValueError("Config requires exactly release, output, adapter, options")
    base = config_path.resolve().parent
    release = Release((base / config["release"]).resolve())
    directory = (base / config["output"]).resolve()
    adapter = load_adapter(config["adapter"], config["options"], directory)
    identity = adapter.identity()
    if not isinstance(identity, dict):
        raise ValueError("identity() must return a JSON object")
    json.dumps(identity, allow_nan=False)
    return release, directory, Runner(release, directory, adapter, identity=identity)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=("init", "prepare", "ingest", "evaluate", "package"))
    parser.add_argument("--config", type=Path, default=Path("run.json"), help="run configuration (default: run.json)")
    parser.add_argument("--confirm-paid-calls", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.stage == "init":
            initialize(args.config)
            return 0
        if not args.config.is_file():
            raise ValueError(f"{args.config} not found. Run python -m harness.runner init, or pass --config FILE")
        if args.stage in ("ingest", "evaluate") and not args.confirm_paid_calls:
            raise ValueError(f"{args.stage} makes paid model and document-system calls; rerun with --confirm-paid-calls")
        release, directory, runner = build(args.config)
        with run_lock(directory):
            if args.stage == "prepare":
                waves = sum(len(w["writes"]) for w in release.waves)
                print(f"release {release.manifest['release']} dataset_sha256 {release.manifest['dataset_sha256'][:12]}…")
                print(f"{waves} writes in {len(release.waves)} waves, {len(release.questions)} questions; identity saved in {directory / 'run.json'}")
            elif args.stage == "ingest":
                runner.ingest()
                print("Ingestion complete.")
            elif args.stage == "evaluate":
                runner.evaluate()
                print("Evaluation complete.")
            else:
                output = runner.package()
                print(f"Wrote {output}")
                print_summary(validate_package(output, release))
    except (ValueError, SubmissionError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
