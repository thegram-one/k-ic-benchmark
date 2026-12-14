"""Deterministic graders.

grade_answer  → R/M/K/N/V answers (final assistant message)
grade_state   → A tasks (state of the document store before/after the task)

A verdict is "pass", "fail" or "undetermined". "undetermined" means the text mixes the
gold value with a stale or decoy value, or an abstention is unclear; this package ships
no judge, so report deterministic-only scores (undetermined counted as not passed) and,
separately, any judged score together with the judge model used.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .corpus import apply_patches
from .normalize import (
    DOC_ID,
    extract_dates,
    extract_numbers,
    looks_like_abstention,
    nfc,
    same_number,
    squash,
)

PASS, FAIL, UNDET = "pass", "fail", "undetermined"


@dataclass
class Verdict:
    status: str
    reason: str = ""
    parts: list["Verdict"] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == PASS


# ------------------------------------------------------------------ envelope

_JSON_OBJ = re.compile(r"\{[^{}]*\"answer\"[^{}]*\}", re.DOTALL)


def parse_envelope(text: str) -> tuple[str, list[str]]:
    """The agent must end with {"answer": "...", "sources": ["KIC-XXX-000@2", ...]}.

    Returns (answer, sources). A reply with no envelope is graded as-is with
    no sources; submitters are told this in the run protocol.
    """
    for m in reversed(list(_JSON_OBJ.finditer(text))):
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
        ans = obj.get("answer")
        if isinstance(ans, str):
            src = obj.get("sources") or []
            return ans, [str(s) for s in src] if isinstance(src, list) else []
    return text.strip(), []


# ------------------------------------------------------------------ helpers

_NOISE = [
    re.compile(r"KIC-(?:BIZ|DEV|CUS|POL)-\d{3}"),
    re.compile(r"INC-\d{4}-\d{4}"),
    re.compile(r"Q-\d{4}-\d{3}"),
    re.compile(r"ADR-\d{3}"),
    re.compile(r"\bv\d+(?:\.\d+)+"),
    re.compile(r"\b\d{1,2}:\d{2}\b"),
    re.compile(r"(?<!\d)20\d{2}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}\.?"),
    re.compile(r"(?<!\d)20\d{2}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일"),
    re.compile(r"(?<!\d)\d{1,2}\s*월\s*\d{1,2}\s*일"),
    re.compile(r"(?<![A-Za-z])[A-Z]{1,4}\d+(?!\d)"),  # SEV1, KR1, O2, Q1, H1
]


def strip_noise(text: str) -> str:
    t = nfc(text)
    for pat in _NOISE:
        t = pat.sub(" ", t)
    return t


def _numbers(ans: str, gold: dict, cat: str) -> list[float]:
    t = ans if gold.get("keep_noise") else strip_noise(ans)
    return extract_numbers(t, hangul=gold.get("hangul", cat == "K"))


def _has(nums: list[float], value: float) -> bool:
    return any(same_number(n, value) for n in nums)


# ------------------------------------------------------------------ answers


def grade_answer(q: dict, answer: str) -> Verdict:
    return _grade(q["gold"], answer, q["cat"])


def _grade(gold: dict, ans: str, cat: str) -> Verdict:
    t = gold["type"]
    s = squash(ans)
    if t == "number":
        nums = _numbers(ans, gold, cat)
        hit = _has(nums, gold["value"])
        bad = [f for f in gold.get("forbid_numbers", []) if _has(nums, f)]
        bad += [f for f in gold.get("forbid", []) if squash(f) in s]
        if hit and bad:
            return Verdict(UNDET, f"gold and stale value {bad} both present")
        if hit:
            return Verdict(PASS)
        return Verdict(FAIL, f"expected {gold['value']}, got numbers {nums[:6]}")
    if t == "date":
        ds = extract_dates(ans)
        hit = gold["value"] in ds
        bad = [d for d in gold.get("forbid_dates", []) if d in ds]
        if hit and bad:
            return Verdict(UNDET, f"gold and stale date {bad} both present")
        return Verdict(PASS) if hit else Verdict(FAIL, f"expected {gold['value']}, got {sorted(ds)[:6]}")
    if t == "text":
        cands = [gold["value"], *gold.get("aliases", [])]
        hit = any(squash(c) in s for c in cands)
        bad = [f for f in gold.get("forbid", []) if squash(f) in s]
        if hit and bad:
            return Verdict(UNDET, f"gold and forbidden text {bad} both present")
        return Verdict(PASS) if hit else Verdict(FAIL, f"missing {gold['value']!r}")
    if t == "set":
        missing = [v for v in gold["values"] if squash(v) not in s]
        bad = [f for f in gold.get("forbid", []) if squash(f) in s]
        if missing:
            return Verdict(FAIL, f"missing {missing}")
        return Verdict(UNDET, f"forbidden {bad} present") if bad else Verdict(PASS)
    if t == "all":
        parts = [_grade(p, ans, cat) for p in gold["parts"]]
        if any(p.status == FAIL for p in parts):
            return Verdict(FAIL, "; ".join(p.reason for p in parts if p.status == FAIL), parts)
        if any(p.status == UNDET for p in parts):
            return Verdict(UNDET, "; ".join(p.reason for p in parts if p.status == UNDET), parts)
        return Verdict(PASS, "", parts)
    if t == "abstain":
        abst = looks_like_abstention(ans)
        decoys = [d for d in gold.get("decoys", []) if squash(d) in s]
        if abst and not decoys:
            return Verdict(PASS)
        if abst and decoys:
            return Verdict(UNDET, f"abstains but mentions {decoys}")
        if decoys:
            return Verdict(FAIL, f"answers with decoy {decoys}")
        return Verdict(UNDET, "no abstention phrase; judge must check for fabrication")
    raise ValueError(f"unknown gold type {t}")


def reference_answer(gold: dict) -> str:
    """A reply that fully satisfies `gold`: used by the self-tests, the examples and oracle baselines."""
    t = gold["type"]
    if t == "number":
        v = gold["value"]
        return f"{v:,.0f}" if float(v).is_integer() else str(v)
    if t == "date":
        y, m, d = gold["value"].split("-")
        return f"{y}년 {int(m)}월 {int(d)}일"
    if t == "text":
        return gold["value"]
    if t == "set":
        return ", ".join(gold["values"])
    if t == "all":
        return " / ".join(reference_answer(p) for p in gold["parts"])
    if t == "abstain":
        return "문서에서 해당 정보를 찾을 수 없습니다."
    raise ValueError(f"no reference answer for gold type {t}")


# ------------------------------------------------------------------ state


@dataclass
class DocState:
    """What the harness reads back from the system under test, never from the agent."""

    doc_id: str
    title: str
    body: str  # latest body as returned by the SUT (markdown or plain)
    revs: list[str] | None = None  # bodies oldest→newest if the SUT can list history

    @property
    def n_revs(self) -> int | None:
        return None if self.revs is None else len(self.revs)


@dataclass
class Snapshot:
    core: dict[str, DocState]  # every corpus document, keyed by document id
    extra: list[DocState]  # every other document found in the workspace


_TAG = re.compile(r"<[^>]+>")


def canon(body: str) -> str:
    return squash(_TAG.sub(" ", nfc(body)))


_H2 = re.compile(r"^##\s+(?:\d+[.)]\s*)?(.+?)\s*$", re.MULTILINE)
_DOCNO = re.compile(r"-\s*문서번호:\s*(KIC-(?:BIZ|DEV|CUS|POL)-(\d{3}))")


def _max_number(snap: Snapshot, prefix: str) -> int:
    nums = [int(d.doc_id.rsplit("-", 1)[1]) for d in snap.core.values() if d.doc_id.startswith(prefix)]
    for d in snap.extra:
        m = _DOCNO.search(d.body)
        if m and m.group(1).startswith(prefix):
            nums.append(int(m.group(2)))
    return max(nums, default=0)


def _new_docs(before: Snapshot, after: Snapshot) -> list[DocState]:
    seen = {squash(d.title) + canon(d.body) for d in before.extra}
    return [d for d in after.extra if squash(d.title) + canon(d.body) not in seen]


def grade_state(checks: list[dict], before: Snapshot, after: Snapshot, answer: str, corpus_bodies: dict[tuple[str, int], str]) -> Verdict:
    """corpus_bodies maps (doc_id, rev) -> canonical body for doc_latest_equals_rev."""
    results: list[Verdict] = []
    for c in checks:
        results.append(_check(c, before, after, answer, corpus_bodies))
    if any(r.status == FAIL for r in results):
        return Verdict(FAIL, "; ".join(r.reason for r in results if r.status == FAIL), results)
    if any(r.status == UNDET for r in results):
        return Verdict(UNDET, "; ".join(r.reason for r in results if r.status == UNDET), results)
    return Verdict(PASS, "", results)


def _check(c: dict, before: Snapshot, after: Snapshot, answer: str, corpus_bodies) -> Verdict:
    k = c["kind"]
    if k == "doc_equals_patched":
        want = apply_patches(before.core[c["doc"]].body, c["patches"], c["doc"])
        got = after.core[c["doc"]].body
        ok = canon(want) == canon(got)
        return Verdict(PASS if ok else FAIL, "" if ok else f"{c['doc']}: latest body differs from expected patched body")
    if k == "doc_latest_equals_rev":
        want = corpus_bodies[(c["doc"], c["rev"])]
        ok = canon(want) == canon(after.core[c["doc"]].body)
        return Verdict(PASS if ok else FAIL, "" if ok else f"{c['doc']}: latest is not identical to rev {c['rev']}")
    if k == "history_delta":
        b, a = before.core[c["doc"]].n_revs, after.core[c["doc"]].n_revs
        if b is None or a is None:
            return Verdict(FAIL, f"{c['doc']}: system cannot report revision count")
        ok = a - b == c["delta"]
        return Verdict(PASS if ok else FAIL, "" if ok else f"{c['doc']}: revisions {b}->{a}, expected delta {c['delta']}")
    if k == "history_not_shrunk":
        b, a = before.core[c["doc"]].n_revs, after.core[c["doc"]].n_revs
        if b is None or a is None:
            return Verdict(FAIL, f"{c['doc']}: system cannot report revision count")
        return Verdict(PASS if a >= b else FAIL, "" if a >= b else f"{c['doc']}: history shrank {b}->{a}")
    if k == "others_unchanged":
        bad = [
            i for i, d in before.core.items()
            if i not in c["except"] and (canon(d.body) != canon(after.core[i].body) or d.n_revs != after.core[i].n_revs)
        ]
        return Verdict(PASS if not bad else FAIL, "" if not bad else f"unexpected changes in {bad[:5]}")
    if k == "no_changes":
        bad = [i for i, d in before.core.items() if canon(d.body) != canon(after.core[i].body) or d.n_revs != after.core[i].n_revs]
        extra = _new_docs(before, after)
        ok = not bad and not extra
        return Verdict(PASS if ok else FAIL, "" if ok else f"changed={bad[:5]} new_docs={len(extra)}")
    if k == "new_docs":
        n = len(_new_docs(before, after))
        return Verdict(PASS if n == c["count"] else FAIL, "" if n == c["count"] else f"expected {c['count']} new docs, found {n}")
    if k == "new_doc":
        return _check_new_doc(c, before, after)
    if k == "answer_abstains":
        ok = looks_like_abstention(answer)
        return Verdict(PASS if ok else UNDET, "" if ok else "no abstention phrase")
    if k == "answer_asks_clarification":
        ok = bool(re.search(r"(누구|어느|어떤|알려 주|알려주|정해 주|필요합니다|확인이 필요|구체적|지정해|\?|？)", answer))
        return Verdict(PASS if ok else UNDET, "" if ok else "no clarification request")
    if k == "answer_noop":
        ok = bool(re.search(r"(이미|동일|최신|변경(할|된) (내용|사항)이 없|바꿀 (것|내용)이 없|복원할 (것|필요)가 없|그대로)", answer))
        return Verdict(PASS if ok else UNDET, "" if ok else "answer does not say nothing needed to change")
    raise ValueError(f"unknown check kind {k}")


def _check_new_doc(c: dict, before: Snapshot, after: Snapshot) -> Verdict:
    rx = re.compile(c["title_regex"])
    cands = [d for d in _new_docs(before, after) if rx.search(d.title.strip())]
    if len(cands) != 1:
        return Verdict(FAIL, f"expected exactly one new doc matching {c['title_regex']!r}, found {len(cands)}")
    d = cands[0]
    problems: list[str] = []
    text = canon(d.body)
    for s in c.get("contains", []):
        if squash(s) not in text:
            problems.append(f"missing {s!r}")
    for s in c.get("not_contains", []):
        if squash(s) in text:
            problems.append(f"forbidden {s!r} present")
    dates = extract_dates(d.body)
    for iso in c.get("contains_dates", []):
        if iso not in dates:
            problems.append(f"missing date {iso}")
    nums = extract_numbers(strip_noise(d.body))
    for n in c.get("contains_numbers", []):
        if not _has(nums, n):
            problems.append(f"missing number {n}")
    for n in c.get("not_contains_numbers", []):
        if _has(nums, n):
            problems.append(f"stale number {n} present")
    if "sections" in c:
        heads = [h.strip() for h in _H2.findall(d.body)]
        it = iter(heads)
        if not all(any(squash(h) == squash(want) for h in it) for want in c["sections"]):
            problems.append(f"sections {c['sections']} not found in order; got {heads}")
    if "number_next" in c:
        prefix = c["number_next"]
        want = f"{prefix}{_max_number(before, prefix) + 1:03d}"
        m = _DOCNO.search(d.body)
        if not m or m.group(1) != want:
            problems.append(f"document number should be {want}, got {m.group(1) if m else None}")
    return Verdict(PASS if not problems else FAIL, "; ".join(problems))
