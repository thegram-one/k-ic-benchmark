"""Question loading and run-time rendering."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from .corpus import ROOT

CATEGORIES = ("R", "M", "K", "N", "V", "A")
EXPECTED_COUNTS = {"R": 115, "M": 70, "K": 54, "N": 37, "V": 168, "A": 56}
CATEGORY_NAMES = {
    "R": "단일 문서 읽기",
    "M": "다문서 종합",
    "K": "한국어 표기 변형",
    "N": "답 없음(환각 방지)",
    "V": "버전 관리",
    "A": "행동·쓰기 과업",
}
WAVE_RE = re.compile(r"\{\{wave:(\d+)\}\}")

def load_questions(root: Path = ROOT) -> list[dict]:
    out: list[dict] = []
    for path in sorted((root / "questions").glob("*.jsonl")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                q = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path.name}:{n}: {e}") from e
            q["split"] = split_of(q["id"])
            out.append(q)
    out.sort(key=lambda q: (CATEGORIES.index(q["cat"]), q["id"]))
    return out


def split_of(qid: str) -> str:
    """Deterministic ~25% dev / ~75% test split. Dev gold is public tuning data."""
    return "dev" if int(hashlib.sha1(qid.encode()).hexdigest(), 16) % 4 == 0 else "test"


def wave_of(q: dict) -> int | None:
    m = WAVE_RE.search(q["q"])
    return int(m.group(1)) if m else None


def render_question(q: dict, ledger: dict[int, str] | None = None) -> str:
    """Replace {{wave:N}} with the wall-clock end of wave N recorded in this run's ledger.

    ledger maps wave number -> ISO-8601 time with offset (e.g. 2026-12-14T12:41:07+09:00).
    """
    text = q["q"]

    def sub(m: re.Match) -> str:
        n = int(m.group(1))
        if not ledger or n not in ledger:
            raise KeyError(f"{q['id']}: ledger has no wave {n}")
        t = datetime.fromisoformat(ledger[n])
        return f"{t.strftime('%Y-%m-%d %H:%M:%S')} (UTC{t.strftime('%z')[:3]}:{t.strftime('%z')[3:]}, 문서 저장소 기록 시각 기준)"

    return WAVE_RE.sub(sub, text)
