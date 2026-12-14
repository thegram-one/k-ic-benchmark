"""`python -m kicb mini [--docs N] [--per-cat K] [--out DIR]`: a small release for smoke runs of a harness.

It keeps N documents (all of their revisions) and, per category, up to K questions whose evidence lies inside them
(plus N questions), in the same file layout as `release/`. A mini release is for checking a connection and measuring cost
and latency; its scores are not comparable with the full release (it carries its own `dataset_sha256`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

from . import RELEASE
from .corpus import ROOT, sha256
from .questions import wave_of


def _docs_of(q: dict) -> set[str]:
    docs = {d for d, _, _ in q.get("ev", [])} | {d for d, _, _ in q.get("stale", [])}
    if "derived" in q:
        docs.add(q["derived"]["doc"])
    return docs


def _cap(qs: list[dict], n: int) -> list[dict]:
    """Take up to n questions, rotating through the primary tags so each kind of question is represented."""
    groups: dict[str, list[dict]] = {}
    for q in qs:
        tag = next((t for t in q.get("tags", []) if t.startswith("v:")), None) or (q.get("tags") or ["-"])[0]
        groups.setdefault(tag, []).append(q)
    out, queues = [], [list(g) for _, g in sorted(groups.items())]
    while len(out) < n and any(queues):
        for g in queues:
            if g and len(out) < n:
                out.append(g.pop(0))
    return sorted(out, key=lambda q: q["id"])


def build(root: Path, out: Path, n_docs: int = 16, per_cat: int = 10, exclude: frozenset[str] = frozenset()) -> dict:
    rel = root / "release"
    corpus = json.loads((rel / "corpus.json").read_text(encoding="utf-8"))
    waves = json.loads((rel / "waves.json").read_text(encoding="utf-8"))
    questions = [json.loads(line) for line in (rel / "questions.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    revs = {d["id"]: len(d["revisions"]) for d in corpus}

    single = Counter()
    for q in questions:
        if q["cat"] in "RKV" and len(_docs_of(q)) == 1:
            single[next(iter(_docs_of(q)))] += 1
    ranked = sorted((d for d in single if revs[d] >= 2 and d not in exclude), key=lambda d: (-single[d], d))
    keep = set(ranked[:n_docs])

    waves_kept = []
    for w in waves:
        writes = [x for x in w["writes"] if x["doc"] in keep]
        if writes:
            waves_kept.append({"wave": w["wave"], "writes": writes})
    have = {w["wave"] for w in waves_kept}

    eligible = [q for q in questions if q["cat"] in "RMKV" and _docs_of(q) and _docs_of(q) <= keep]
    eligible += [q for q in questions if q["cat"] == "N"]
    eligible = [q for q in eligible if wave_of(q) is None or wave_of(q) in have]
    picked = [q for cat in "RMKNV" for q in _cap([x for x in eligible if x["cat"] == cat], per_cat)]
    corpus_kept = [d for d in corpus if d["id"] in keep]

    if out.exists():
        shutil.rmtree(out)
    (out / "release" / "corpus").mkdir(parents=True)
    for d in corpus_kept:
        for r in d["revisions"]:
            dest = out / "release" / r["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(rel / r["path"], dest)
    texts = {
        "corpus.json": json.dumps(corpus_kept, ensure_ascii=False, indent=1) + "\n",
        "waves.json": json.dumps(waves_kept, ensure_ascii=False, indent=1) + "\n",
        "questions.jsonl": "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in picked),
    }
    for name, text in texts.items():
        (out / "release" / name).write_text(text, encoding="utf-8")
    hashes = {name: sha256(text) for name, text in texts.items()}
    manifest = {
        "release": f"{RELEASE}-mini",
        "documents": len(corpus_kept),
        "revisions": sum(len(d["revisions"]) for d in corpus_kept),
        "waves": len(waves_kept),
        "questions": len(picked),
        "questions_by_category": dict(sorted(Counter(q["cat"] for q in picked).items())),
        "sha256": hashes,
        "dataset_sha256": hashlib.sha256("".join(f"{k}:{v}\n" for k, v in sorted(hashes.items())).encode()).hexdigest(),
    }
    (out / "release" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    import sys

    ap = argparse.ArgumentParser(prog="python -m kicb mini", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--docs", type=int, default=16)
    ap.add_argument("--per-cat", type=int, default=10)
    ap.add_argument("--exclude", nargs="*", default=[], help="document ids to leave out (for example ones a previous run left behind)")
    ap.add_argument("--out", type=Path, default=Path("tmp/mini"))
    args = ap.parse_args(sys.argv[2:] if argv is None else argv)
    m = build(ROOT, args.out, args.docs, args.per_cat, frozenset(args.exclude))
    print(json.dumps(m, ensure_ascii=False, indent=1))
    return 0
