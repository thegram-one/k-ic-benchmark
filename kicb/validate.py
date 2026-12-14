"""Release validation. Runs with no model and no network; exit code 1 on any error.

Every gold answer must be derivable from the corpus text itself, every stale
(superseded) value must really be absent from the revision the question targets,
and no question may contain its own answer. Added document text is checked for
length floors, copied sentences, particle slips, invented identifiers and values
that only a later revision introduces. These checks are deterministic; they do not
replace running models with and without the corpus (see docs/CONSTRUCTION.md).
"""
from __future__ import annotations

import ast
import json
import operator
import re
import sys
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path

from .corpus import ROOT, Corpus, load_corpus, sha256
from .graders import DOC_ID, strip_noise
from .normalize import extract_dates, extract_numbers, same_number, squash
from .questions import EXPECTED_COUNTS, WAVE_RE, load_questions

WEEKDAYS = "월화수목금토일"
LATEST_TAGS = {"v:latest", "v:status", "v:supersede", "v:revert"}
_WD1 = re.compile(r"(20\d{2})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\s*\((월|화|수|목|금|토|일)\)")
_WD2 = re.compile(r"(?<![\d.])(\d{1,2})월\s*(\d{1,2})일\s*\((월|화|수|목|금|토|일)\)")
_QUANTITY = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*([%가-힣A-Za-z]?)")

_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.USub: operator.neg,
}


def safe_eval(expr: str) -> float:
    def ev(n: ast.AST) -> float:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError(f"unsupported expression: {expr}")
    return ev(ast.parse(expr, mode="eval"))


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, qid: str, msg: str) -> None:
        self.errors.append(f"{qid}: {msg}")

    def warn(self, qid: str, msg: str) -> None:
        self.warnings.append(f"{qid}: {msg}")


def check_corpus(c: Corpus, rep: Report) -> None:
    titles: Counter[str] = Counter()
    for d in c.docs.values():
        titles[d.title] += 1
        for r in d.revisions:
            where = f"{d.id}@{r.rev}"
            if unicodedata.normalize("NFC", r.body) != r.body:
                rep.err(where, "body not NFC")
            if f"- 문서번호: {d.id}" not in r.body:
                rep.err(where, "missing '- 문서번호' header line")
            for m in _WD1.finditer(r.body):
                y, mo, dd, wd = int(m[1]), int(m[2]), int(m[3]), m[4]
                try:
                    actual = WEEKDAYS[date(y, mo, dd).weekday()]
                except ValueError:
                    rep.err(where, f"impossible date {m[0]}")
                    continue
                if actual != wd:
                    rep.err(where, f"weekday mismatch {m[0]} (actual {actual})")
            for m in _WD2.finditer(r.body):
                try:
                    actual = WEEKDAYS[date(2026, int(m[1]), int(m[2])).weekday()]
                except ValueError:
                    rep.err(where, f"impossible date {m[0]}")
                    continue
                if actual != m[3]:
                    rep.err(where, f"weekday mismatch {m[0]} (2026 → {actual})")
            for ref in DOC_ID.findall(r.body):
                if ref not in c.docs:
                    rep.err(where, f"references unknown document {ref}")
            _check_arithmetic(where, r.body, rep)
    for t, n in titles.items():
        if n > 1:
            rep.err("corpus", f"duplicate title {t}")


_AMOUNT = re.compile(r"[\d,]+(?:\.\d+)?")
_SUMS = ("합계", "총계")


def _cell_number(cell: str) -> float | None:
    if not re.fullmatch(r"[\d,]+(?:\.\d+)?(?:원|건|명|인일)?", cell):
        return None
    return float(_AMOUNT.match(cell).group(0).replace(",", ""))


def _tables(body: str):
    cur: list[list[str]] = []
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            cells = [x.strip() for x in s.strip("|").split("|")]
            if not set("".join(cells)) <= set("-: "):
                cur.append(cells)
        elif cur:
            yield cur
            cur = []
    if cur:
        yield cur


def _check_arithmetic(where: str, body: str, rep: Report) -> None:
    # 1) a table whose last row is 합계/총계 must sum each numeric column above it
    for rows in _tables(body):
        if len(rows) > 2 and rows[-1][0] in _SUMS:
            total = rows[-1]
            for col in range(1, len(total)):
                want = _cell_number(total[col])
                parts = [_cell_number(r[col]) for r in rows[1:-1] if col < len(r)]
                if want is None or not parts or any(p is None for p in parts):
                    continue
                if abs(sum(parts) - want) > 1e-6:
                    rep.err(where, f"table column {col} sums to {sum(parts):g}, row '{total[0]}' says {want:g}")
    # 2) quotation: 소계 − 할인 + 부가세 = 합계, and line items add up to 소계
    sub = re.search(r"- 소계: ([\d,]+)원", body)
    if sub:
        subtotal = int(sub.group(1).replace(",", ""))
        items = [int(x.replace(",", "")) for x in re.findall(r"\| [\d,]+원 \| ([\d,]+)원 \|\s*$", body, re.MULTILINE)]
        if sum(items) != subtotal:
            rep.err(where, f"line items sum to {sum(items)}, 소계 says {subtotal}")
        disc = re.search(r"- 할인: (\d+)% \(([\d,]+)원\)", body)
        discount = 0
        if disc:
            discount = int(disc.group(2).replace(",", ""))
            if subtotal * int(disc.group(1)) != discount * 100:
                rep.err(where, f"할인 {disc.group(1)}% of {subtotal} is not {discount}")
        vat = int(re.search(r"- 부가세\(10%\): ([\d,]+)원", body).group(1).replace(",", ""))
        total = int(re.search(r"- 합계: ([\d,]+)원", body).group(1).replace(",", ""))
        if (subtotal - discount) != vat * 10 or subtotal - discount + vat != total:
            rep.err(where, f"공급가액/부가세/합계 mismatch: {subtotal - discount}, {vat}, {total}")


def _in(c: Corpus, doc: str, rev: int, quote: str) -> bool | None:
    if doc not in c.docs or not 1 <= rev <= len(c.docs[doc].revisions):
        return None
    return quote in c.docs[doc].body(rev)


def _derivable(gold: dict, quotes: list[str], q: dict) -> str | None:
    """Return a problem description, or None when gold is supported by the quotes."""
    t = gold["type"]
    blob = "\n".join(quotes)
    if t == "number":
        if "calc" in q:
            return None if same_number(safe_eval(q["calc"]), gold["value"]) else f"calc {q['calc']} != {gold['value']}"
        nums = extract_numbers(blob)
        return None if any(same_number(n, gold["value"]) for n in nums) else f"number {gold['value']} not in evidence {nums[:8]}"
    if t == "date":
        return None if gold["value"] in extract_dates(blob) else f"date {gold['value']} not in evidence"
    if t == "text":
        cands = [gold["value"], *gold.get("aliases", [])]
        return None if any(squash(x) in squash(blob) for x in cands) else f"text {gold['value']!r} not in evidence"
    if t == "set":
        miss = [v for v in gold["values"] if squash(v) not in squash(blob)]
        return None if not miss else f"set values not in evidence: {miss}"
    if t == "all":
        for p in gold["parts"]:
            sub = _derivable(p, quotes, {k: v for k, v in q.items() if k != "calc"} if p["type"] != "number" else q)
            if sub:
                return sub
        return None
    return None


def check_questions(c: Corpus, qs: list[dict], rep: Report) -> None:
    ids = [q["id"] for q in qs]
    for i, n in Counter(ids).items():
        if n > 1:
            rep.err(i, "duplicate id")
    counts = Counter(q["cat"] for q in qs)
    for cat, want in EXPECTED_COUNTS.items():
        if counts[cat] != want:
            rep.err("questions", f"category {cat}: {counts[cat]} questions, expected {want}")
    all_text = "\n".join(r.body for d in c.docs.values() for r in d.revisions)
    referenced: Counter[str] = Counter()
    for q in qs:
        qid, cat, gold = q["id"], q["cat"], q["gold"]
        if not re.fullmatch(rf"Q-{cat}-\d{{3}}", qid):
            rep.err(qid, "id does not match category")
        wave = WAVE_RE.search(q["q"])
        ev_quotes: list[str] = []
        for doc, rev, quote in q.get("ev", []):
            ok = _in(c, doc, rev, quote)
            if ok is None:
                rep.err(qid, f"evidence points to missing {doc}@{rev}")
                continue
            if not ok:
                rep.err(qid, f"evidence quote not in {doc}@{rev}: {quote[:50]!r}")
            ev_quotes.append(quote)
            referenced[doc] += 1
            latest = len(c.docs[doc].revisions)
            tags = q.get("tags", [])
            on_latest = quote in c.docs[doc].body(latest)
            if (cat in "RMK" or LATEST_TAGS & set(tags)) and not on_latest:
                rep.err(qid, f"{cat} evidence quote must hold in the latest revision of {doc} ({latest}): {quote[:40]!r}")
            if cat == "V" and "v:first" in tags and rev != 1:
                rep.err(qid, "v:first evidence must be rev 1")
            if cat == "V" and "v:previous" in tags and rev != latest - 1:
                rep.err(qid, f"v:previous evidence must be rev {latest - 1} of {doc}")
            if cat == "V" and wave and rev != min(int(wave.group(1)), latest):
                rep.err(qid, f"as-of wave {wave.group(1)} evidence must be rev {min(int(wave.group(1)), latest)}")
        stale_quotes: list[str] = []
        for doc, rev, quote in q.get("stale", []):
            ok = _in(c, doc, rev, quote)
            if not ok:
                rep.err(qid, f"stale quote not in {doc}@{rev}: {quote[:50]!r}")
            stale_quotes.append(quote)
            for edoc, erev, _ in q.get("ev", []):
                if edoc == doc and quote in c.docs[doc].body(erev):
                    rep.err(qid, f"stale quote also present in target revision {doc}@{erev}: {quote[:40]!r}")
        if "derived" in q:
            d = q["derived"]
            doc = c.docs[d["doc"]]
            if d["field"] == "revision_count" and len(doc.revisions) != d["value"]:
                rep.err(qid, f"revision_count is {len(doc.revisions)}")
            if d["field"] == "removed_in_rev":
                first_absent = next((r.rev for r in doc.revisions if d["text"] not in r.body), None)
                if first_absent != d["value"]:
                    rep.err(qid, f"text first absent in rev {first_absent}, expected {d['value']}")
            if d["field"] == "added_in_rev":
                first_present = next((r.rev for r in doc.revisions if d["text"] in r.body), None)
                if first_present != d["value"]:
                    rep.err(qid, f"text first present in rev {first_present}, expected {d['value']}")
            if d["field"] == "table_count":
                body = doc.body(d.get("rev", len(doc.revisions)))
                got = _count_rows(body, d["col"], d["match"])
                if got != d["value"]:
                    rep.err(qid, f"table_count is {got}, expected {d['value']}")
        elif cat in "RMKV" and gold["type"] != "abstain":
            if not ev_quotes:
                rep.err(qid, "no evidence")
            problem = _derivable(gold, ev_quotes + stale_quotes, q)
            if problem:
                rep.err(qid, problem)
        if cat in "RMKV" and (cat in "RMK" or LATEST_TAGS & set(q.get("tags", []))):
            for doc, rev, quote in q.get("stale", []):
                if quote in c.docs[doc].body(len(c.docs[doc].revisions)):
                    rep.err(qid, f"stale quote is still present in the latest revision of {doc}: {quote[:40]!r}")
        if cat == "N":
            if q.get("ev"):
                rep.err(qid, "N questions must have no evidence")
            for a in q.get("absent", []):
                hay = c.docs[a["doc"]] if "doc" in a else None
                body = "\n".join(r.body for r in hay.revisions) if hay else all_text
                if squash(a["text"]) in squash(body):
                    rep.err(qid, f"'absent' text {a['text']!r} is present in corpus")
            if not q.get("absent"):
                rep.err(qid, "N question needs an 'absent' proof")
            for dec in gold.get("decoys", []):
                if squash(dec) not in squash(all_text):
                    rep.warn(qid, f"decoy {dec!r} not found in corpus")
        if cat == "A":
            if gold["type"] != "state":
                rep.err(qid, "A gold must be state")
            for chk in gold["checks"]:
                if chk["kind"] == "doc_equals_patched":
                    from .corpus import apply_patches
                    try:
                        body = apply_patches(c.docs[chk["doc"]].latest.body, chk["patches"], qid)
                        if body == c.docs[chk["doc"]].latest.body:
                            rep.err(qid, "patch is a no-op")
                    except ValueError as e:
                        rep.err(qid, str(e))
                if chk["kind"] == "doc_latest_equals_rev":
                    d = c.docs[chk["doc"]]
                    if not 1 <= chk["rev"] <= len(d.revisions):
                        rep.err(qid, "restore target rev missing")
                    elif d.body(chk["rev"]) == d.latest.body:
                        rep.err(qid, "restore target equals latest (not a restore)")
                if chk["kind"] == "new_doc":
                    re.compile(chk["title_regex"])
        # leak check
        if "choice" not in q.get("tags", []):
            leak = _leaks(q, gold)
            if leak:
                rep.err(qid, f"question text contains its answer: {leak}")
        for f in gold.get("forbid_numbers", []):
            if not any(same_number(n, f) for n in extract_numbers(all_text)):
                rep.warn(qid, f"forbid_numbers {f} never appears in corpus")
        for g in _number_golds(gold):
            want = _units(ev_quotes, g["value"])
            for f in g.get("forbid_numbers", []) if want else []:
                stray = _units(ev_quotes, f) - want
                if stray:
                    rep.err(qid, f"forbid_numbers {f} stands in the evidence as {f}{sorted(stray)[0]}, a different quantity than the answer: "
                            "a faithful answer quoting it is not stale; forbid the stale phrase in 'forbid' instead")


def _number_golds(gold: dict):
    if gold["type"] == "all":
        for part in gold["parts"]:
            yield from _number_golds(part)
    elif gold["type"] == "number":
        yield gold


def _units(quotes: list[str], value: float) -> set[str]:
    """The first character of the word after each place the quotes state `value`: its unit, or "" for a bare number."""
    return {m.group(3) for q in quotes for m in _QUANTITY.finditer(strip_noise(q))
            if same_number(float(m.group(1).replace(",", "") + (m.group(2) or "")), value)}


def _leaks(q: dict, gold: dict) -> str | None:
    text = WAVE_RE.sub("", q["q"])
    t = gold["type"]
    if t == "text":
        for cand in [gold["value"], *gold.get("aliases", [])]:
            if len(squash(cand)) >= 3 and squash(cand) in squash(text):
                return cand
    elif t == "number" and gold["value"] >= 10:
        if any(same_number(n, gold["value"]) for n in extract_numbers(text)):
            return str(gold["value"])
    elif t == "date":
        if gold["value"] in extract_dates(text):
            return gold["value"]
    elif t in ("all",):
        for p in gold["parts"]:
            r = _leaks(q, p)
            if r:
                return r
    elif t == "set":
        # a diff question legitimately names nothing; require not all values to be pre-stated
        stated = [v for v in gold["values"] if squash(v) in squash(text)]
        if len(stated) == len(gold["values"]):
            return str(stated)
    return None


def _count_rows(body: str, col: str, pattern: str) -> int:
    for rows in _tables(body):
        if col in rows[0]:
            idx = rows[0].index(col)
            return sum(1 for r in rows[1:] if idx < len(r) and re.search(pattern, r[idx]))
    raise ValueError(f"no table with column {col!r}")


_PLAN_FEE = {"스타터": (150_000, 5, 20_000), "프로": (450_000, 10, 25_000), "엔터프라이즈": (1_500_000, 50, 15_000)}


def check_ledgers(c: Corpus, rep: Report) -> None:
    dep = c.docs["KIC-DEV-030"]
    reports = {
        1: re.search(r"\| 프로덕션 배포 횟수 \| \d+회 \| (\d+)회", c.docs["KIC-BIZ-017"].latest.body),
        2: re.search(r"\| 프로덕션 배포 횟수 \| \d+회 \| (\d+)회", c.docs["KIC-BIZ-003"].latest.body),
        3: re.search(r"\| 프로덕션 배포 횟수 \| \d+회 \| (\d+)회", c.docs["KIC-BIZ-018"].latest.body),
    }
    for r in dep.revisions:
        where = f"KIC-DEV-030@{r.rev}"
        months = Counter()
        for rows in _tables(r.body):
            if rows[0][0] == "번호":
                for row in rows[1:]:
                    m = re.match(r"(\d{4})\. (\d{1,2})\. (\d{1,2})\.", row[1])
                    months[int(m[2])] += 1
        for mo in (1, 2, 3):
            stated = re.search(rf"\| {mo}월 \| (\d+)건 \|", r.body)
            if not stated or int(stated[1]) != months[mo]:
                rep.err(where, f"{mo}월 summary {stated and stated[1]} != {months[mo]} rows")
            if reports[mo] and int(reports[mo][1]) != months[mo]:
                rep.err(where, f"{mo}월 monthly report says {reports[mo][1]}, ledger has {months[mo]} rows")
    ledger1 = {r[1]: r for r in next(t for t in _tables(cus_doc.revisions[0].body) if t[0][0] == "번호")[1:-1]} if (cus_doc := c.docs["KIC-CUS-023"]) else {}
    matched = 0
    for d in c.docs.values():
        if d.kind != "계약요약":
            continue
        m = re.match(r"\[계약 요약\] (\S+) ", d.title)
        row = ledger1.get(m[1]) if m else None
        if not row:
            continue
        matched += 1
        b = d.revisions[0].body
        plan = re.search(r"- 플랜: (\S+)", b)[1]
        users = re.search(r"- 사용자 수: (\d+)명", b)[1] + "명"
        fee_ = re.search(r"- 월 이용료: ([\d,]+원)", b)[1]
        end = re.search(r"~ (\d{4}\. \d{1,2}\. \d{1,2}\.)", b)[1]
        if (plan, users, fee_, end) != (row[2], row[3], row[4], row[5]):
            rep.err(f"{d.id}@1", f"{m[1]} contract {(plan, users, fee_, end)} disagrees with ledger row {tuple(row[2:])}")
    if matched < 14:
        rep.err("KIC-CUS-023", f"only {matched} contract summaries match ledger customers")
    cus = c.docs["KIC-CUS-023"]
    for r in cus.revisions:
        where = f"KIC-CUS-023@{r.rev}"
        rows = next(t for t in _tables(r.body) if t[0][0] == "번호")[1:-1]
        stated = int(re.search(r"- 고객사 수: (\d+)곳", r.body)[1])
        if stated != len(rows):
            rep.err(where, f"고객사 수 {stated} != {len(rows)} rows")
        for row in rows:
            plan, users = row[2], int(row[3][:-1])
            base, inc, per = _PLAN_FEE[plan]
            want = base + max(0, users - inc) * per
            if int(row[4][:-1].replace(",", "")) != want:
                rep.err(where, f"{row[1]}: fee {row[4]} != formula {want:,}")
            if row[1] == "가온식품㈜":
                contract = c.docs["KIC-CUS-001"].body(min(r.rev, len(c.docs["KIC-CUS-001"].revisions)))
                cu = int(re.search(r"- 사용자 수: (\d+)명", contract)[1])
                cf = int(re.search(r"- 월 이용료: ([\d,]+)원", contract)[1].replace(",", ""))
                if (cu, cf) != (users, int(row[4][:-1].replace(",", ""))):
                    rep.err(where, f"가온식품㈜ row {users}명/{row[4]} disagrees with KIC-CUS-001@{r.rev} {cu}명/{cf:,}원")


# Minimum length of the latest revision, in characters, by document kind. The corpus is only
# a useful retrieval benchmark when documents look like real working documents.
LONG_KINDS = {
    "런북", "API명세", "취업규칙", "규정", "정책", "가이드", "지침", "절차", "기준", "사업계획", "교육자료",
    "보안점검", "규약", "방침", "강령", "제도", "체크리스트", "SLA", "가격정책",
}
SHORT_KINDS = {"회의록", "미팅기록", "견적서", "계약요약"}
FLOORS = {"long": 5000, "mid": 4000, "short": 3500}


def floor_for(kind: str) -> int:
    return FLOORS["long" if kind in LONG_KINDS else "short" if kind in SHORT_KINDS else "mid"]


def check_lengths(c: Corpus, rep: Report) -> None:
    for d in c.docs.values():
        need = floor_for(d.kind)
        for r in d.revisions:
            if r.chars < need:
                rep.err(f"{d.id}@{r.rev}", f"{r.chars} chars, floor for {d.kind} is {need}")


_REF_ID = re.compile(r"(?<![\w-])(?:INC-\d{4}-\d{4}|ADR-\d{3}|DEP-\d{3}|Q-\d{4}-\d{3}|v\d+\.\d+\.\d+)(?![\w-])")


def check_extensions(c: Corpus, rep: Report, root: Path = ROOT) -> None:
    """Extension text may only mention identifiers and versions the core corpus already defines."""
    from .corpus import _load_extensions, _load_revisions

    exts = _load_extensions(root)
    known: set[str] = set()
    for d in c.docs.values():
        known.update(_REF_ID.findall(d.core or d.revisions[0].body))
    for items in _load_revisions(root).values():
        for it in items:
            for p in it["patches"]:
                known.update(_REF_ID.findall(p["replace"]))
    label = re.compile(r"^\s*[-*] ([^:\n|]{1,24}):", re.MULTILINE)
    for doc_id, text in exts.items():
        for ref in sorted(set(_REF_ID.findall(text)) - known):
            rep.err(doc_id, f"extension mentions {ref}, which the core corpus never defines")
        core = c.docs[doc_id].core
        clash = sorted(set(label.findall(text)) & set(label.findall(core)))
        if clash:
            rep.err(doc_id, f"extension reuses list labels of the core text (a second value for the same field): {clash}")
        heads = [ln.rstrip() for ln in c.docs[doc_id].revisions[0].body.splitlines() if ln.startswith("#")]
        dup = sorted({h for h in heads if heads.count(h) > 1})
        if dup:
            rep.err(doc_id, f"duplicate headings after extension: {dup}")
    revs = _load_revisions(root)
    tok = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]{3,}|\d{4}\. ?\d{1,2}\. ?\d{1,2}\.|\d[\d,]{3,}")
    for doc_id, text in exts.items():
        have = set(tok.findall(c.docs[doc_id].core))
        for it in revs.get(doc_id, []):
            for p in it["patches"]:
                fresh = set(tok.findall(p["replace"])) - set(tok.findall(p["find"])) - have
                gone = set(tok.findall(p["find"])) - set(tok.findall(p["replace"]))
                for t in sorted(fresh):
                    if not t.startswith("KIC-") and re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", text):
                        rep.err(doc_id, f"extension mentions {t!r}, which only revision {it['rev']} introduces")
                for t in sorted(gone):
                    if not t.startswith("KIC-") and re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", text):
                        rep.err(doc_id, f"extension repeats {t!r}, which revision {it['rev']} rewrites")
    check_diversity(exts, rep)
    for doc_id, text in exts.items():
        for bad in _particle_slips(text):
            rep.err(doc_id, f"particle does not agree with the preceding noun: {bad!r}")


_SENT_SPLIT = re.compile(r"(?<=\.)\s+|\n")


def check_diversity(exts: dict[str, str], rep: Report, limit: float = 0.12) -> None:
    """Added text must be written for its document, not copied between documents."""
    seen: dict[str, set[str]] = {}
    per_doc: dict[str, list[str]] = {}
    for doc_id, text in exts.items():
        sents = [s.strip() for s in _SENT_SPLIT.split(text) if len(s.strip()) >= 30 and not s.startswith("<!--")]
        per_doc[doc_id] = sents
        for s in set(sents):
            seen.setdefault(s, set()).add(doc_id)
    for doc_id, text in exts.items():
        shared = sum(len(s) for s in per_doc[doc_id] if len(seen[s]) >= 3)
        if shared > limit * max(len(text), 1):
            rep.err(doc_id, f"{shared / len(text):.0%} of the added text is sentences copied into 3+ extension files (limit {limit:.0%})")


def _has_batchim(ch: str) -> bool:
    return (ord(ch) - 0xAC00) % 28 != 0


_PARTICLE = re.compile(r"([가-힣])(가|를|와|을|은)(?=[\s,.)\]]|$)")
_GA_NOUNS = ("증가", "평가", "정가", "상가", "병가", "공가", "특가", "성가", "영가", "장가", "방가", "감가", "가가", "참가", "출가", "염가", "입가")
_EUN_OK = ("나은", "모은", "보은", "고은")  # 더 나은, 모은 돈: verb forms, not particles
_FIX = {"가": "이", "를": "을", "와": "과", "을": "를", "은": "는"}


def _particle_bad(text: str, m: re.Match) -> bool:
    prev, p = m.group(1), m.group(2)
    jong = (ord(prev) - 0xAC00) % 28
    word = re.split(r"\s", text[max(0, m.start() - 12) : m.end()])[-1]
    return (
        (p == "가" and jong not in (0, 4, 8) and not word.endswith(_GA_NOUNS))  # 인가·할가 end in ㄴ/ㄹ
        or (p in ("를", "와") and jong != 0)
        or (p in ("을", "은") and jong == 0 and not word.endswith(_EUN_OK))
    )


def _particle_slips(text: str) -> list[str]:
    """Obvious 받침 disagreement: 담당가, 반응를, 담당와, 서비스을, 서비스은. Verb endings are not touched."""
    return [text[max(0, m.start() - 6) : m.end()] for m in _PARTICLE.finditer(text) if _particle_bad(text, m)]


def fix_particles(text: str) -> str:
    """Rewrite the particles `_particle_slips` reports (담당가 → 담당이, 반응를 → 반응을)."""
    return _PARTICLE.sub(lambda m: m.group(1) + (_FIX[m.group(2)] if _particle_bad(text, m) else m.group(2)), text)


def check_patches_fresh(c: Corpus, rep: Report, root: Path = ROOT) -> None:
    """A revision may only introduce text the previous revision did not already carry."""
    from .corpus import _load_revisions

    for doc_id, items in _load_revisions(root).items():
        d = c.docs[doc_id]
        for it in items:
            prev = d.body(it["rev"] - 1)
            for p in it["patches"]:
                if p["replace"] in p["find"]:
                    continue  # a pure deletion or shortening introduces nothing
                new = p["replace"].replace(p["find"], "").strip() if p["find"] in p["replace"] else p["replace"].strip()
                if len(new) >= 6 and new in prev:
                    rep.err(f"{doc_id}@{it['rev']}", f"patch inserts text already present before: {new[:50]!r}")


def _gold_values(g: dict, acc: dict | None = None) -> dict:
    acc = acc if acc is not None else {"texts": [], "numbers": [], "dates": []}
    t = g["type"]
    if t == "text":
        acc["texts"] += [g["value"], *g.get("aliases", [])]
    elif t == "set":
        acc["texts"] += g["values"]
    elif t == "number":
        acc["numbers"].append(g["value"])
    elif t == "date":
        acc["dates"].append(g["value"])
    elif t == "all":
        for p in g["parts"]:
            _gold_values(p, acc)
    acc["texts"] = [x for x in acc["texts"] if len(x) >= 2]
    return acc


_NUM_TOKEN = re.compile(r"(?<![\d.])\d[\d,]*(?:\.\d+)?")
_DATE_TOKEN = re.compile(r"\d{4}\. ?\d{1,2}\. ?\d{1,2}\.|\d{1,2}월 ?\d{1,2}일")
_NUM_RX, _DATE_RX = r"(\d[\d,]*(?:\.\d+)?)", r"(\d{4}\. ?\d{1,2}\. ?\d{1,2}\.|\d{1,2}월 ?\d{1,2}일)"
_TEXT_RX = r"([^\s|]+(?: [^\s|]+){0,2})"


def _quote_pattern(quote: str, gold: dict):
    """Regex that matches the quote with only the answer-bearing tokens left open."""
    vals = _gold_values(gold)
    spans: list[tuple[int, int, str]] = []
    free = lambda i: not any(s <= i < e for s, e, _ in spans)
    for t in sorted(vals["texts"], key=len, reverse=True):
        i = quote.find(t)
        if i >= 0 and free(i):
            spans.append((i, i + len(t), "text"))
    for m in _DATE_TOKEN.finditer(quote):
        if extract_dates(m.group(0)) & set(vals["dates"]) and free(m.start()):
            spans.append((m.start(), m.end(), "date"))
    for m in _NUM_TOKEN.finditer(quote):
        if free(m.start()) and any(same_number(float(m.group(0).replace(",", "")), v) for v in vals["numbers"]):
            spans.append((m.start(), m.end(), "number"))
    if not spans:
        return None
    spans.sort()
    pieces, kinds, literal, pos = [], [], "", 0
    for s, e, kind in spans:
        if s < pos:
            return None
        pieces += [re.escape(quote[pos:s]), {"text": _TEXT_RX, "number": _NUM_RX, "date": _DATE_RX}[kind]]
        literal += quote[pos:s]
        kinds.append(kind)
        pos = e
    pieces.append(re.escape(quote[pos:]))
    literal += quote[pos:]
    if len(re.sub(r"[\s|\-:()\[\].,#*`]", "", literal)) < 4:
        return None
    return re.compile("".join(pieces)), kinds


def check_competing(c: Corpus, qs: list[dict], rep: Report) -> None:
    """The sentence a gold answer rests on must not have a same-shaped sibling with another value
    in the same revision (the usual way a long document makes a question ambiguous)."""
    for q in qs:
        if q["gold"]["type"] in ("abstain", "state"):
            continue
        vals = _gold_values(q["gold"])
        for doc, rev, quote in q.get("ev", []):
            built = _quote_pattern(quote, q["gold"])
            if built is None:
                continue
            pat, kinds = built
            targets = [(f"{doc}@{rev}", c.body(doc, rev))]
            for where, text in targets:
                for m in pat.finditer(text):
                    if m.group(0) == quote or m.group(0) in q.get("rivals_ok", []):
                        continue
                    for kind, got in zip(kinds, m.groups()):
                        if kind == "number":
                            bad = not any(same_number(float(got.replace(",", "")), v) for v in vals["numbers"])
                        elif kind == "date":
                            bad = not (extract_dates(got) & set(vals["dates"]))
                        else:
                            bad = not any(squash(got) in squash(t) or squash(t) in squash(got) for t in vals["texts"])
                        if bad:
                            rep.err(q["id"], f"{where} holds a competing statement for {quote[:40]!r} ({doc}@{rev}): {m.group(0)[:70]!r}")
                            break


def validate(root: Path = ROOT) -> Report:
    rep = Report()
    c = load_corpus(root)
    check_corpus(c, rep)
    check_lengths(c, rep)
    check_extensions(c, rep, root)
    check_patches_fresh(c, rep, root)
    check_ledgers(c, rep)
    qs = load_questions(root)
    check_questions(c, qs, rep)
    check_competing(c, qs, rep)
    return rep


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[2:] if argv is None else argv
    only = [a for a in argv if a.startswith("KIC-")]
    rep = validate()
    c = load_corpus()
    qs = load_questions()
    short = [d for d in c.docs.values() if d.latest.chars < floor_for(d.kind)]
    sizes = sorted(d.latest.chars for d in c.docs.values())
    print(f"docs={len(c.docs)} revisions={c.total_revisions()} waves={c.waves()} questions={len(qs)}")
    print(f"latest chars: median={sizes[len(sizes) // 2]} min={sizes[0]} max={sizes[-1]} total={sum(sizes)}; below floor: {len(short)}")
    if only:
        for i in only:
            d = c.docs[i]
            print(f"  {i} {d.kind} latest={d.latest.chars} floor={floor_for(d.kind)}")
        show = lambda msgs: [m for m in msgs if any(i in m for i in only)]
    else:
        print("by category:", dict(Counter(q['cat'] for q in qs)))
        print("by split:", dict(Counter(q['split'] for q in qs)))
        cited = {d for q in qs for d, _, _ in q.get("ev", [])}
        print(f"documents cited as evidence: {len(cited)} of {len(c.docs)} (the rest are distractors)")
        show = lambda msgs: msgs
    for w in show(rep.warnings):
        print("WARN ", w)
    for e in show(rep.errors):
        print("ERROR", e)
    print(f"{len(rep.errors)} errors, {len(rep.warnings)} warnings" + (" (all docs)" if only else ""))
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
