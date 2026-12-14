#!/usr/bin/env python3
"""Grade an answers file offline, or self-check the graders with oracle answers.

    python3 examples/grade_answers.py --oracle
    python3 examples/grade_answers.py my_answers.jsonl [--split test] [--out verdicts.jsonl]

Input: one JSON object per line, {"id": "Q-R-001", "answer": "<final assistant message>"}.
The message may end with the envelope {"answer": "...", "sources": ["KIC-BIZ-003@1"]}.
A question without an answer line counts as failed.

Action tasks (category A) are graded from document snapshots taken before and after the task
(kicb.graders.grade_state, see docs/RUN_PROTOCOL.md) and are not part of this script.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kicb.graders import FAIL, PASS, UNDET, grade_answer, parse_envelope, reference_answer  # noqa: E402
from kicb.questions import CATEGORIES, CATEGORY_NAMES, load_questions  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("answers", nargs="?", help="answers.jsonl")
    ap.add_argument("--oracle", action="store_true", help="answer every question with its reference answer (grader self-check)")
    ap.add_argument("--split", choices=("dev", "test"), help="grade only this split")
    ap.add_argument("--out", help="write one verdict per question to this JSONL file")
    args = ap.parse_args()
    if bool(args.answers) == args.oracle:
        ap.error("give an answers file or --oracle")

    qs = [q for q in load_questions() if q["cat"] != "A" and (not args.split or q["split"] == args.split)]
    if args.oracle:
        answers = {q["id"]: reference_answer(q["gold"]) for q in qs}
    else:
        answers = {}
        for n, line in enumerate(Path(args.answers).read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                row = json.loads(line)
                answers[row["id"]] = row["answer"]
        unknown = sorted(set(answers) - {q["id"] for q in load_questions()})
        if unknown:
            print(f"warning: {len(unknown)} answer ids are not questions of this release, e.g. {unknown[:3]}", file=sys.stderr)

    tally: dict[str, Counter] = {cat: Counter() for cat in CATEGORIES if cat != "A"}
    rows = []
    for q in qs:
        if q["id"] not in answers:
            status, reason = FAIL, "no answer"
        else:
            text, _sources = parse_envelope(answers[q["id"]])
            v = grade_answer(q, text)
            status, reason = v.status, v.reason
        tally[q["cat"]][status] += 1
        rows.append({"id": q["id"], "cat": q["cat"], "split": q["split"], "status": status, "reason": reason})

    print(f"{'범주':<22}{'문항':>6}{'통과':>6}{'실패':>6}{'미정':>6}{'통과율':>9}")
    total = Counter()
    for cat, c in tally.items():
        n = sum(c.values())
        if not n:
            continue
        total.update(c)
        print(f"{cat} {CATEGORY_NAMES[cat]:<18}{n:>6}{c[PASS]:>6}{c[FAIL]:>6}{c[UNDET]:>6}{c[PASS] / n:>9.1%}")
    n = sum(total.values())
    print(f"{'합계(A 제외)':<22}{n:>6}{total[PASS]:>6}{total[FAIL]:>6}{total[UNDET]:>6}{total[PASS] / n:>9.1%}")
    print("미정(undetermined)은 통과로 세지 않았습니다. 판정자(judge)를 쓰면 따로 보고하세요.")
    if args.out:
        Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
