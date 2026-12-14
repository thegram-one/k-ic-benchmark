"""`python -m kicb brief KIC-XXX-NNN ...`: what an author needs before extending a document.

Prints the core text, the later revisions that will rewrite it, the sentences questions rely on
and the strings that must never appear, so that added text cannot disturb a gold answer.
"""
from __future__ import annotations

import sys

from .corpus import ROOT, _load_extensions, _load_revisions, load_corpus
from .graders import DOC_ID
from .questions import load_questions
from .validate import floor_for


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[2:] if argv is None else argv
    ids = [a for a in argv if a.startswith("KIC-")]
    c = load_corpus()
    qs = load_questions()
    revs = _load_revisions(ROOT)
    exts = _load_extensions(ROOT)
    banned = sorted({a["text"] for q in qs if q["cat"] == "N" for a in q.get("absent", []) if "doc" not in a})
    print("FORBIDDEN EVERYWHERE (never write these strings anywhere):")
    print("  " + " | ".join(banned))
    for i in ids:
        d = c.docs[i]
        core = d.core or d.revisions[0].body
        print(f"\n{'=' * 78}\n{i} · kind={d.kind} · domain={d.domain} · core={len(core)} chars · floor={floor_for(d.kind)} chars "
              f"· extension file {'EXISTS' if i in exts else 'missing'}: corpus/extend/{i}.md\n{'=' * 78}")
        print("--- CORE TEXT (revision 1; keep every line untouched) ---")
        print(core)
        refs = sorted({r for r in DOC_ID.findall(core) if r != i})
        if refs:
            print("--- DOCUMENTS THE CORE REFERENCES (read them for context) ---")
            print("  " + ", ".join(f"{r} {c.docs[r].title}" for r in refs))
        if revs.get(i):
            print("--- LATER REVISIONS THAT REWRITE THE CORE (never state the old or the new values in added text) ---")
            for it in revs[i]:
                print(f"  rev {it['rev']} ({it['kind']}): {it['note']}")
                for p in it["patches"]:
                    print(f"    - {p['find']!r}\n    + {p['replace']!r}")
        quotes = []
        for q in qs:
            for key in ("ev", "stale"):
                for doc, rev, quote in q.get(key, []):
                    if doc == i:
                        quotes.append(f"  {q['id']} [{key} rev {rev}] {quote}")
        if quotes:
            print("--- SENTENCES QUESTIONS RELY ON (added text must not restate them with another value) ---")
            print("\n".join(quotes))
        absent = [a["text"] for q in qs if q["cat"] == "N" for a in q.get("absent", []) if a.get("doc") == i]
        if absent:
            print("--- STRINGS THAT MUST NOT APPEAR IN THIS DOCUMENT ---")
            print("  " + " | ".join(absent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
