"""Inert contract fixture, not an agent or a benchmark result.

It keeps ingested documents in files under the run's output directory so the runner can be exercised end to
end with no model and no document service. Every answer says the information is not in the documents, so
the score it produces carries no meaning except that the pipeline runs.

    python -m harness.runner init      # then set "adapter" in run.json to "examples.offline_adapter:OfflineAdapter"
    python -m harness.runner prepare
    python -m harness.runner ingest --confirm-paid-calls
    python -m harness.runner evaluate --confirm-paid-calls
    python -m harness.runner package
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from harness.adapter import InteractionRecord
from harness.runner import INGEST_MARK
from kicb.graders import DocState, Snapshot

REPLY = "문서에서 해당 정보를 찾을 수 없습니다."
ANSWER = REPLY + "\n" + json.dumps({"answer": REPLY, "sources": []}, ensure_ascii=False)


class OfflineAdapter:
    def __init__(self, options: dict, work_dir: Path):
        if options:
            raise ValueError("The offline fixture takes no options")
        self.dir = work_dir / "offline_docs"
        self.dir.mkdir(parents=True, exist_ok=True)

    def identity(self) -> dict:
        return {"fixture": True, "version": 1}

    def _docs(self) -> dict[str, DocState]:
        out = {}
        for p in sorted(self.dir.glob("*.json")):
            v = json.loads(p.read_text(encoding="utf-8"))
            out[v["doc_id"]] = DocState(v["doc_id"], v["title"], v["revs"][-1], v["revs"])
        return out

    def _reply(self, request, text: str) -> InteractionRecord:
        return InteractionRecord({"model": "offline-contract-fixture"}, [
            {"role": "user", "content": request.message},
            {"role": "assistant", "content": text, "usage": {"input_tokens": 0, "output_tokens": 0}},
        ])

    def run_interaction(self, request) -> InteractionRecord:
        if request.phase == "ingestion":
            body = request.message.split(INGEST_MARK, 1)[1]
            path = self.dir / f"{request.doc_id}.json"
            revs = json.loads(path.read_text(encoding="utf-8"))["revs"] if path.exists() else []
            path.write_text(json.dumps({"doc_id": request.doc_id, "title": body.splitlines()[0].lstrip("# ").strip(), "revs": revs + [body]},
                                       ensure_ascii=False), encoding="utf-8")
            return self._reply(request, "저장했습니다.")
        return self._reply(request, ANSWER)

    def freeze(self, label: str) -> dict:
        docs = self._docs()
        return {"label": label, "documents": len(docs), "sha256": hashlib.sha256(json.dumps(
            {k: d.revs for k, d in docs.items()}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}

    def verify_checkpoint(self, label: str, checkpoint: dict) -> None:
        if checkpoint != self.freeze(label):
            raise ValueError("Offline checkpoint changed")

    def restore(self, label: str, checkpoint: dict) -> None:
        pass  # inert fixture: tasks never change the stored documents

    def snapshot(self) -> Snapshot:
        return Snapshot(self._docs(), [])

    def total_cost_usd(self, phase: str) -> float:
        return 0.0  # no model or service calls
