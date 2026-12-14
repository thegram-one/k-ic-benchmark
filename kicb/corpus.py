"""Load the K-IC Benchmark corpus: documents, each with an ordered revision history.

Authoring format
----------------
corpus/docs/*.md   revision-1 bodies, bundled:

    <!-- kicb:doc id="KIC-BIZ-001" domain="biz" kind="품의서" -->
    # 제목
    본문 ...
    <!-- kicb:end -->

corpus/revisions.py   add(doc, rev, kind, note, *patches); a patch is (find, replace[, all]).
                      `find` must occur exactly once in the previous body unless `all` is set.

Revision k of every document is written in wave k. Bodies are byte-identical for every
consumer because they are produced by exact patching; no model is involved.
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOMAINS = ("biz", "dev", "cus", "pol")
REVISION_KINDS = (
    "value_update",  # 값(금액·날짜·수량·담당자) 변경
    "clause_add",  # 조항·항목 추가
    "clause_remove",  # 조항·항목 삭제
    "status_change",  # 문서 상태 변경(초안→승인 등)
    "typo_fix",  # 의미 변화 없는 오탈자·서식 수정
    "revert",  # 이전 개정의 값으로 되돌림
    "supersede_notice",  # 다른 문서로 대체됨 표시
)

_DOC_RE = re.compile(
    r"<!-- kicb:doc (?P<attrs>.*?) -->\n(?P<body>.*?)\n<!-- kicb:end -->", re.DOTALL
)
_ATTR_RE = re.compile(r'(\w+)="([^"]*)"')


@dataclass(frozen=True)
class Revision:
    rev: int
    kind: str  # "create" for rev 1
    note: str
    body: str
    sha256: str

    @property
    def chars(self) -> int:
        return len(self.body)


@dataclass
class Doc:
    id: str
    domain: str
    kind: str
    title: str
    revisions: list[Revision] = field(default_factory=list)

    @property
    def latest(self) -> Revision:
        return self.revisions[-1]

    def body(self, rev: int) -> str:
        return self.revisions[rev - 1].body


@dataclass
class Corpus:
    docs: dict[str, Doc]

    def body(self, doc_id: str, rev: int) -> str:
        return self.docs[doc_id].body(rev)

    def waves(self) -> int:
        return max(len(d.revisions) for d in self.docs.values())

    def revisions_in_wave(self, wave: int) -> list[tuple[Doc, Revision]]:
        return [(d, d.revisions[wave - 1]) for d in self.docs.values() if len(d.revisions) >= wave]

    def total_revisions(self) -> int:
        return sum(len(d.revisions) for d in self.docs.values())


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _title(body: str) -> str:
    first = body.lstrip().splitlines()[0]
    if not first.startswith("# "):
        raise ValueError(f"body must start with an H1 heading, got: {first!r}")
    return first[2:].strip()


def apply_patches(body: str, patches: list[dict], where: str) -> str:
    for i, p in enumerate(patches):
        find, repl = p["find"], p["replace"]
        n = body.count(find)
        if p.get("all"):
            if n < 1:
                raise ValueError(f"{where} patch {i}: find not present: {find!r}")
        elif n != 1:
            raise ValueError(f"{where} patch {i}: find occurs {n} times (need exactly 1): {find!r}")
        body = body.replace(find, repl)
    return body


def _load_revisions(root: Path) -> dict[str, list[dict]]:
    merged: dict[str, list[dict]] = {}
    for path in sorted((root / "corpus").glob("revisions*.py")):
        spec = importlib.util.spec_from_file_location(f"kicb_{path.stem}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for doc_id, items in mod.R.items():
            merged.setdefault(doc_id, []).extend(items)
    return merged


def load_corpus(root: Path = ROOT) -> Corpus:
    docs: dict[str, Doc] = {}
    for path in sorted((root / "corpus" / "docs").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for m in _DOC_RE.finditer(text):
            attrs = dict(_ATTR_RE.findall(m.group("attrs")))
            body = m.group("body").strip("\n") + "\n"
            doc_id = attrs["id"]
            if unicodedata.normalize("NFC", body) != body:
                raise ValueError(f"{doc_id}: body is not NFC")
            if doc_id in docs:
                raise ValueError(f"duplicate doc id {doc_id}")
            if attrs["domain"] not in DOMAINS or not doc_id.startswith(f"KIC-{attrs['domain'].upper()}-"):
                raise ValueError(f"{doc_id}: bad domain {attrs['domain']}")
            doc = Doc(id=doc_id, domain=attrs["domain"], kind=attrs["kind"], title=_title(body))
            doc.revisions.append(Revision(1, "create", "최초 작성", body, sha256(body)))
            docs[doc_id] = doc
    for doc_id, items in _load_revisions(root).items():
        if doc_id not in docs:
            raise ValueError(f"revisions for unknown doc {doc_id}")
        doc = docs[doc_id]
        for item in items:
            if item["rev"] != len(doc.revisions) + 1:
                raise ValueError(f"{doc_id}: revisions must be consecutive, got rev {item['rev']}")
            if item["kind"] not in REVISION_KINDS:
                raise ValueError(f"{doc_id} rev {item['rev']}: unknown kind {item['kind']}")
            body = apply_patches(doc.latest.body, item["patches"], f"{doc_id} rev {item['rev']}")
            if unicodedata.normalize("NFC", body) != body:
                raise ValueError(f"{doc_id} rev {item['rev']}: body is not NFC")
            if body == doc.latest.body:
                raise ValueError(f"{doc_id} rev {item['rev']}: patch changes nothing")
            doc.revisions.append(Revision(item["rev"], item["kind"], item["note"], body, sha256(body)))
    return Corpus(dict(sorted(docs.items())))
