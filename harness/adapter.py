"""Public interaction boundary; gold answers and grading specifications never cross it."""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Literal, Protocol

from kicb.graders import Snapshot

Phase = Literal["ingestion", "questions", "tasks"]
CostPhase = Literal["ingestion", "tests"]


@dataclass(frozen=True)
class Interaction:
    phase: Phase
    interaction_id: str
    message: str  # send exactly once, unchanged, as the only user message of a fresh conversation
    work_dir: Path
    wave: int | None = None  # ingestion only: the write wave this document belongs to
    doc_id: str | None = None  # ingestion only
    rev: int | None = None  # ingestion only


@dataclass
class InteractionRecord:
    settings: dict
    messages: list[dict]
    duration_ms: float | None = None
    attempts: list[dict] = field(default_factory=list)


class Adapter(Protocol):
    def identity(self) -> dict:
        """Pin system, model, harness and dependency versions and configuration; omit credentials."""
        ...

    def run_interaction(self, request: Interaction) -> InteractionRecord:
        """Run one fresh conversation with your agent and document system and return the recorded messages."""
        ...

    def freeze(self, label: str) -> dict:
        """After all writes of a wave are complete (indexing included), return a JSON checkpoint identity."""
        ...

    def verify_checkpoint(self, label: str, checkpoint: dict) -> None:
        """Raise if the document system no longer matches the checkpoint."""
        ...

    def restore(self, label: str, checkpoint: dict) -> None:
        """Return the document system to the checkpoint state (called before every A task)."""
        ...

    def snapshot(self) -> Snapshot:
        """Read every corpus document (title, body, revision bodies) directly from the system, not from the agent.

        Raise NotImplementedError if the system cannot be read back; A tasks are then recorded as unsupported.
        """
        ...

    def total_cost_usd(self, phase: CostPhase) -> float:
        """Completed phase cost, including agent calls, document-system processing, retries and background work.

        Exclude grading and infrastructure. Read durable accounting records so collection can resume without agent calls.
        """
        ...


def load_adapter(target: str, options: dict, work_dir: Path) -> Adapter:
    module, separator, name = target.partition(":")
    if not separator or not module or not name:
        raise ValueError("adapter must be a module:factory import path")
    factory = getattr(import_module(module), name)
    return factory(options, work_dir)
