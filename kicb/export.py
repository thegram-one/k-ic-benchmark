"""Export the frozen release: one file per document revision, write waves, questions, hashes.

    python -m kicb export

Output is deterministic; running it twice yields byte-identical files.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

from . import RELEASE
from .corpus import ROOT, load_corpus, sha256
from .questions import load_questions
from .validate import validate


def _dump(path: Path, obj) -> str:
    text = json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False) + "\n"
    path.write_text(text, encoding="utf-8")
    return sha256(text)


def export(root: Path = ROOT) -> dict:
    rep = validate(root)
    if rep.errors:
        raise SystemExit("refusing to export an invalid release:\n" + "\n".join(rep.errors[:20]))
    out = root / "release"
    if out.exists():
        shutil.rmtree(out)
    (out / "corpus").mkdir(parents=True)
    c = load_corpus(root)
    qs = load_questions(root)

    docs = []
    for d in c.docs.values():
        revs = []
        for r in d.revisions:
            rel = f"corpus/{d.id}/r{r.rev}.md"
            p = out / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(r.body, encoding="utf-8")
            revs.append({"rev": r.rev, "kind": r.kind, "note": r.note, "chars": r.chars, "sha256": r.sha256, "path": rel})
        docs.append({"id": d.id, "domain": d.domain, "kind": d.kind, "title": d.title, "revisions": revs})
    h_corpus = _dump(out / "corpus.json", docs)

    waves = [
        {"wave": w, "writes": [{"doc": d.id, "rev": r.rev, "path": f"corpus/{d.id}/r{r.rev}.md"} for d, r in c.revisions_in_wave(w)]}
        for w in range(1, c.waves() + 1)
    ]
    h_waves = _dump(out / "waves.json", waves)

    lines = [json.dumps(q, ensure_ascii=False, sort_keys=False) for q in qs]
    text = "\n".join(lines) + "\n"
    (out / "questions.jsonl").write_text(text, encoding="utf-8")
    h_questions = sha256(text)

    manifest = {
        "release": RELEASE,
        "documents": len(c.docs),
        "revisions": c.total_revisions(),
        "waves": c.waves(),
        "questions": len(qs),
        "questions_by_category": dict(sorted(Counter(q["cat"] for q in qs).items())),
        "questions_by_split": dict(sorted(Counter(q["split"] for q in qs).items())),
        "documents_by_domain": dict(sorted(Counter(d.domain for d in c.docs.values()).items())),
        "sha256": {"corpus.json": h_corpus, "waves.json": h_waves, "questions.jsonl": h_questions},
    }
    manifest["dataset_sha256"] = hashlib.sha256(
        "".join(f"{k}:{v}\n" for k, v in sorted(manifest["sha256"].items())).encode()
    ).hexdigest()
    _dump(out / "manifest.json", manifest)
    return manifest


def main() -> int:
    m = export()
    print(json.dumps(m, ensure_ascii=False, indent=1))
    return 0
