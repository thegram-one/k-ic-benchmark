"""The omp-based adapter and the mini release, with a stub `omp` executable (no model, no network)."""
import json
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from examples.omp_adapter import OmpAdapter, convert_messages
from harness.adapter import Interaction
from harness.runner import ROOT, Release, Runner
from harness.submission import validate_package
from kicb.mini import build

STUB = textwrap.dedent(
    f"""\
    #!{sys.executable}
    import json, sys
    argv = sys.argv[1:]
    if argv == ["--version"]:
        print("omp/stub"); raise SystemExit(0)
    prompt = argv[argv.index("-p") + 1]
    usage = {{"input": 10, "output": 5, "cacheRead": 100, "cacheWrite": 0, "cost": {{"total": 0.001}}}}
    call = {{"type": "toolCall", "id": "t1", "name": "mcp__x_search", "arguments": {{"query": "q"}}}}
    messages = [
        {{"role": "user", "content": [{{"type": "text", "text": prompt}}]}},
        {{"role": "assistant", "content": [call], "usage": usage}},
        {{"role": "toolResult", "toolCallId": "t1", "toolName": "mcp__x_search", "content": [{{"type": "text", "text": "[]"}}], "isError": False}},
        {{"role": "assistant", "content": [{{"type": "text", "text": "문서에서 해당 정보를 찾을 수 없습니다."}}], "usage": usage}},
    ]
    print(json.dumps({{"type": "session"}}))
    print(json.dumps({{"type": "agent_end", "messages": messages}}))
    """
)
OPTS = {"server": "x", "read_tools": ["mcp__x_search", "mcp__x_fetch"], "write_tools": ["mcp__x_create"],
        "location": "x 작업 공간의 전용 폴더", "settle_s": 0}


def stub(directory: Path) -> str:
    path = directory / "omp-stub"
    path.write_text(STUB, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class Convert(unittest.TestCase):
    def test_roles_tool_calls_and_usage(self):
        raw = [
            {"role": "user", "content": [{"type": "text", "text": "질문"}]},
            {"role": "assistant", "content": [{"type": "text", "text": "찾아보겠습니다"},
                                              {"type": "toolCall", "id": "t1", "name": "mcp__x_search", "arguments": {"q": 1}}],
             "usage": {"input": 4, "output": 3, "cacheRead": 10, "cacheWrite": 20}},
            {"role": "toolResult", "toolCallId": "t1", "toolName": "mcp__x_search", "content": [{"type": "text", "text": "결과"}], "isError": False},
        ]
        out = convert_messages(raw, "시스템")
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant", "tool"])
        self.assertEqual(out[1]["content"], "질문")
        self.assertEqual(out[2]["usage"], {"input_tokens": 34, "output_tokens": 3})  # prompt tokens include cache reads and writes
        self.assertEqual(out[2]["tool_calls"][0]["name"], "mcp__x_search")
        self.assertEqual((out[3]["name"], out[3]["content"]), ("mcp__x_search", "결과"))


class Command(unittest.TestCase):
    def test_mcp_only_and_phase_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            ad = OmpAdapter({**OPTS, "omp": "omp"}, Path(tmp))
            q = ad.command(Interaction("questions", "Q-R-001", "질문", Path(tmp)))
            i = ad.command(Interaction("ingestion", "w1-KIC-BIZ-001-r1", "저장", Path(tmp), 1, "KIC-BIZ-001", 1))
            self.assertEqual(q[q.index("--only-mcp") + 1], "x")
            self.assertEqual(q[q.index("--tools") + 1], "mcp__x_search,mcp__x_fetch")  # questions: read tools only
            self.assertEqual(i[i.index("--tools") + 1], "mcp__x_search,mcp__x_fetch,mcp__x_create")
            for tool in ("bash", "read", "write", "web_search", "edit"):  # no built-in tool is ever enabled
                self.assertNotIn(tool, q[q.index("--tools") + 1].split(","))
            self.assertIn("x 작업 공간의 전용 폴더", q[q.index("--system-prompt") + 1])
            self.assertEqual(q[q.index("-p") + 1], "질문")


class Mini(unittest.TestCase):
    def test_mini_release_is_a_valid_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = build(ROOT, Path(tmp) / "mini", n_docs=6, per_cat=4)
            rel = Release(Path(tmp) / "mini")  # verifies the file hashes against its manifest
            self.assertEqual(rel.manifest["dataset_sha256"], m["dataset_sha256"])
            docs = {d for w in rel.waves for x in w["writes"] for d in [x["doc"]]}
            self.assertEqual(len(docs), 6)
            for q in rel.questions:
                self.assertNotEqual(q["cat"], "A")
                self.assertTrue({d for d, _, _ in q.get("ev", [])} <= docs, q["id"])
                self.assertLessEqual(sum(1 for x in rel.questions if x["cat"] == q["cat"]), 4)


class EndToEnd(unittest.TestCase):
    def test_runner_with_stub_omp_packages_a_valid_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            build(ROOT, d / "mini", n_docs=4, per_cat=3)
            rel = Release(d / "mini")
            adapter = OmpAdapter({**OPTS, "omp": stub(d)}, d / "run")
            runner = Runner(rel, d / "run", adapter, identity=adapter.identity())
            runner.ingest()
            runner.evaluate()
            out = runner.package()
            summary = validate_package(out, rel)
            self.assertEqual(summary["total"]["n"], len(rel.questions))
            self.assertAlmostEqual(adapter.total_cost_usd("ingestion"), 0.002 * sum(len(w["writes"]) for w in rel.waves), places=6)
            self.assertGreater(adapter.total_cost_usd("tests"), 0)
            row = json.loads(next((d / "run" / "ingestion").glob("*.json")).read_text(encoding="utf-8"))["row"]
            self.assertEqual([m["role"] for m in row["messages"]], ["system", "user", "assistant", "tool", "assistant"])


if __name__ == "__main__":
    unittest.main()
