"""Submission package: recorded evidence for one run, validated before and after it is written.

The ZIP contains exactly `ingestion.json` and `tests.json`. Nothing here calls a model.
"""
from __future__ import annotations

import json
import math
import zipfile
from pathlib import Path

from .durable_json import load_json

ROLES = {"system", "user", "assistant", "tool"}
STATUSES = {"pass", "fail", "undetermined"}
MAX_MEMBER_BYTES = 512 * 1024 * 1024


class SubmissionError(ValueError):
    pass


def check_settings(settings, where: str) -> None:
    if not isinstance(settings, dict) or not isinstance(settings.get("model"), str) or not settings["model"]:
        raise SubmissionError(f"{where}: settings must be an object with a non-empty 'model'")
    try:
        json.dumps(settings, allow_nan=False)
    except (TypeError, ValueError) as e:
        raise SubmissionError(f"{where}: settings are not valid JSON: {e}") from e


def check_messages(messages, where: str) -> None:
    if not isinstance(messages, list) or not messages:
        raise SubmissionError(f"{where}: messages must be a non-empty list")
    for i, m in enumerate(messages):
        if not isinstance(m, dict) or m.get("role") not in ROLES:
            raise SubmissionError(f"{where}: message {i} needs a role in {sorted(ROLES)}")
        if not isinstance(m.get("content"), (str, list)):
            raise SubmissionError(f"{where}: message {i} needs string or list content")
        if m["role"] == "assistant":
            usage = m.get("usage")
            ok = isinstance(usage, dict) and all(
                isinstance(usage.get(k), int) and not isinstance(usage.get(k), bool) and usage[k] >= 0
                for k in ("input_tokens", "output_tokens")
            )
            if not ok:
                raise SubmissionError(f"{where}: assistant message {i} needs API-reported usage input_tokens/output_tokens")


def final_answer(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m["role"] == "assistant" and isinstance(m["content"], str) and m["content"].strip():
            return m["content"]
    raise SubmissionError("conversation has no final assistant text")


def check_total_cost(value, phase: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise SubmissionError(f"{phase}: total_cost_usd must be a finite number >= 0, got {value!r}")
    return float(value)


def shared_settings(rows_settings: list[dict], phase: str) -> dict:
    first = rows_settings[0]
    for s in rows_settings[1:]:
        if s != first:
            raise SubmissionError(
                f"{phase}: model settings changed during the run; start a new output directory for different settings"
            )
    return first


def write_zip(output: Path, ingestion: dict, tests: dict) -> Path:
    if output.exists():
        raise SubmissionError(f"{output} already exists; packaging will not overwrite it")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for name, value in (("ingestion.json", ingestion), ("tests.json", tests)):
            text = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=1) + "\n"
            z.writestr(name, text.encode("utf-8"))
    return output


def read_zip(path: Path) -> tuple[dict, dict]:
    with zipfile.ZipFile(path) as z:
        names = [i.filename for i in z.infolist()]
        if sorted(names) != ["ingestion.json", "tests.json"]:
            raise SubmissionError(f"{path.name} must contain exactly ingestion.json and tests.json, got {names}")
        for info in z.infolist():
            if info.file_size > MAX_MEMBER_BYTES or info.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
                raise SubmissionError(f"{info.filename}: unsupported or oversized member")
        return load_json(z.read("ingestion.json")), load_json(z.read("tests.json"))


def validate_package(path: Path, release) -> dict:
    """Check a package against the release it claims; returns the grading summary."""
    ingestion, tests = read_zip(path)
    if ingestion.get("dataset_sha256") != release.manifest["dataset_sha256"]:
        raise SubmissionError("ingestion.json was produced for a different release")
    expected = [f"w{w['wave']}-{x['doc']}-r{x['rev']}" for w in release.waves for x in w["writes"]]
    got = [row["id"] for row in ingestion["interactions"]]
    if got != expected:
        raise SubmissionError(f"ingestion has {len(got)} interactions in a different order than the {len(expected)} release writes")
    check_total_cost(ingestion.get("total_cost_usd"), "ingestion")
    check_total_cost(tests.get("total_cost_usd"), "tests")
    ids = [q["id"] for q in release.questions]
    rows = {row["id"]: row for row in tests["tests"]}
    if sorted(rows) != sorted(ids) or len(rows) != len(tests["tests"]):
        raise SubmissionError("tests.json must hold exactly one row for every question of the release")
    for row in rows.values():
        if row["grading"]["status"] not in STATUSES:
            raise SubmissionError(f"{row['id']}: unknown grading status")
        if not row.get("unsupported"):
            check_messages(row["messages"], row["id"])
    return tests["summary"]
