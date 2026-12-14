"""The participant runner end to end with no model: an inert fixture, an oracle, and the failure modes."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from examples.offline_adapter import OfflineAdapter
from harness.adapter import InteractionRecord
from harness.runner import ROOT, Release, Runner, initialize
from harness.submission import SubmissionError, read_zip, validate_package
from kicb.corpus import apply_patches
from kicb.graders import reference_answer

RELEASE = Release(ROOT)
BY_ID = {q["id"]: q for q in RELEASE.questions}


class OracleAdapter(OfflineAdapter):
    """Answers every question from its gold and performs the exact edit of every edit task."""

    calls = 0

    def run_interaction(self, request):
        type(self).calls += 1
        if request.phase == "questions":
            gold = BY_ID[request.interaction_id]["gold"]
            answer = reference_answer(gold)
            return self._reply(request, answer + "\n" + json.dumps({"answer": answer, "sources": []}, ensure_ascii=False))
        if request.phase == "tasks":
            for check in BY_ID[request.interaction_id]["gold"]["checks"]:
                if check["kind"] == "doc_equals_patched":
                    path = self.dir / f"{check['doc']}.json"
                    v = json.loads(path.read_text(encoding="utf-8"))
                    v["revs"].append(apply_patches(v["revs"][-1], check["patches"], request.interaction_id))
                    path.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
            return self._reply(request, "수정했습니다.")
        return super().run_interaction(request)

    def restore(self, label, checkpoint):
        # undo edits: keep only the revisions that existed at the checkpoint
        for p in self.dir.glob("*.json"):
            v = json.loads(p.read_text(encoding="utf-8"))
            n = len([w for w in RELEASE.waves for x in w["writes"] if x["doc"] == v["doc_id"]])
            v["revs"] = v["revs"][:n]
            p.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")


def run_all(adapter_cls, directory: Path) -> Runner:
    adapter = adapter_cls({}, directory)
    runner = Runner(RELEASE, directory, adapter, identity=adapter.identity())
    runner.ingest()
    runner.evaluate()
    return runner


class Offline(unittest.TestCase):
    def test_pipeline_runs_and_package_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            runner = run_all(OfflineAdapter, d)
            out = runner.package()
            summary = validate_package(out, RELEASE)
            ingestion, tests = read_zip(out)
            self.assertEqual(len(ingestion["interactions"]), 400)
            self.assertEqual(len(tests["tests"]), 500)
            self.assertEqual(summary["total"]["n"], 500)
            self.assertEqual(summary["by_category"]["N"]["pass"], 37)  # the inert fixture abstains every time
            self.assertEqual(summary["by_category"]["R"]["pass"], 0)
            self.assertEqual(sorted(ingestion["ledger"]), ["1", "2", "3", "4", "5"])
            with self.assertRaises(SubmissionError):
                runner.package()  # never overwrites a package

    def test_message_boundary_is_enforced_and_evidence_is_kept(self):
        class Altered(OfflineAdapter):
            def run_interaction(self, request):
                rec = super().run_interaction(request)
                rec.messages[0]["content"] = request.message + " (edited)"
                return rec

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            adapter = Altered({}, d)
            runner = Runner(RELEASE, d, adapter, identity=adapter.identity())
            with self.assertRaises(SubmissionError):
                runner.ingest()
            self.assertTrue(list((d / "ingestion").glob("*.returned")))  # the paid response is not lost

    def test_usage_is_required(self):
        class NoUsage(OfflineAdapter):
            def run_interaction(self, request):
                rec = super().run_interaction(request)
                del rec.messages[1]["usage"]
                return rec

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            adapter = NoUsage({}, d)
            with self.assertRaises(SubmissionError):
                Runner(RELEASE, d, adapter, identity=adapter.identity()).ingest()

    def test_changed_identity_needs_a_new_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            adapter = OfflineAdapter({}, d)
            Runner(RELEASE, d, adapter, identity={"a": 1})
            with self.assertRaises(ValueError):
                Runner(RELEASE, d, adapter, identity={"a": 2})

    def test_init_writes_starter_files_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.getcwd()
            os.chdir(tmp)
            try:
                initialize(Path("run.json"))
                cfg = json.loads(Path("run.json").read_text(encoding="utf-8"))
                self.assertEqual(set(cfg), {"release", "output", "adapter", "options"})
                self.assertEqual((Path(tmp) / cfg["release"]).resolve(), ROOT.resolve())
                with self.assertRaises(ValueError):
                    initialize(Path("run.json"))
            finally:
                os.chdir(old)


class Oracle(unittest.TestCase):
    def test_oracle_passes_every_answer_and_every_edit_task_and_resume_repeats_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            runner = run_all(OracleAdapter, d)
            out = runner.package()
            summary = validate_package(out, RELEASE)
            for cat in "RMKNV":
                s = summary["by_category"][cat]
                self.assertEqual(s["pass"], s["n"], cat)
            edits = [q for q in RELEASE.questions if q["cat"] == "A" and any(c["kind"] == "doc_equals_patched" for c in q["gold"]["checks"])]
            _, tests = read_zip(out)
            graded = {row["id"]: row["grading"]["status"] for row in tests["tests"]}
            self.assertGreater(len(edits), 15)
            self.assertTrue(all(graded[q["id"]] == "pass" for q in edits), [q["id"] for q in edits if graded[q["id"]] != "pass"])
            # a second run over the same output directory makes no new calls
            OracleAdapter.calls = 0
            adapter = OracleAdapter({}, d)
            again = Runner(RELEASE, d, adapter, identity=adapter.identity())
            again.ingest()
            again.evaluate()
            self.assertEqual(OracleAdapter.calls, 0)


if __name__ == "__main__":
    unittest.main()
