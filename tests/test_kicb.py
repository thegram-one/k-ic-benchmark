"""Offline checks: normalization, release validity, and grader self-consistency.

The self-consistency tests synthesize a perfect answer and a stale answer for every
question from the corpus alone. A grader that accepts the stale answer, or rejects the
perfect one, would silently favour or punish a system under test.
"""
import copy
import unittest

from kicb.corpus import apply_patches, load_corpus
from kicb.graders import FAIL, PASS, UNDET, DocState, Snapshot, canon, grade_answer, grade_state, parse_envelope, reference_answer
from kicb.normalize import extract_dates, extract_numbers, hangul_to_int, looks_like_abstention, squash
from kicb.questions import load_questions, render_question, split_of
from kicb.validate import Report, check_questions, validate

C = load_corpus()
QS = load_questions()
BY_ID = {q["id"]: q for q in QS}


perfect = reference_answer


class Normalize(unittest.TestCase):
    def test_korean_amounts(self):
        self.assertEqual(extract_numbers("1억 2,500만 원"), [125000000.0])
        self.assertEqual(extract_numbers("약 3천만 원"), [30000000.0])
        self.assertEqual(extract_numbers("60,000만 원"), [600000000.0])
        self.assertEqual(extract_numbers("142만 원"), [1420000.0])

    def test_hangul_numerals_only_when_asked(self):
        self.assertEqual(extract_numbers("일이 있어요"), [])
        self.assertEqual(extract_numbers("육천육백만 원", hangul=True), [66000000.0])
        self.assertEqual(hangul_to_int("이천오백"), 2500)

    def test_dates(self):
        got = extract_dates("2026. 2. 13.(금), 2026년 3월 5일, '26.04.01, 4월 2일")
        self.assertEqual(got, {"2026-02-13", "2026-03-05", "2026-04-01", "2026-04-02"})

    def test_abstention(self):
        self.assertTrue(looks_like_abstention("문서에 해당 내용이 없습니다."))
        self.assertFalse(looks_like_abstention("3일입니다."))

    def test_squash_ignores_spacing_and_punctuation(self):
        self.assertEqual(squash("재택 근무"), squash("재택근무"))
        self.assertEqual(squash("12,749,000원"), squash("12749000원"))


class Release(unittest.TestCase):
    def test_release_validates(self):
        rep = validate()
        self.assertEqual(rep.errors, [])

    def test_shape(self):
        self.assertEqual(len(C.docs), 200)
        self.assertEqual(C.total_revisions(), 400)
        self.assertEqual([len(C.revisions_in_wave(w)) for w in range(1, 6)], [200, 148, 45, 6, 1])
        self.assertEqual(len(QS), 500)

    def test_split_is_stable(self):
        self.assertEqual(split_of("Q-R-001"), split_of("Q-R-001"))
        self.assertGreater(sum(q["split"] == "dev" for q in QS), 20)

    def test_wave_rendering(self):
        q = BY_ID["Q-V-015"]
        text = render_question(q, {1: "2026-12-14T12:41:07+09:00"})
        self.assertIn("2026-12-14 12:41:07", text)
        self.assertNotIn("{{", text)
        with self.assertRaises(KeyError):
            render_question(q, {})


class AnswerGraders(unittest.TestCase):
    def test_perfect_answers_pass(self):
        for q in QS:
            if q["cat"] == "A":
                continue
            v = grade_answer(q, perfect(q["gold"]))
            self.assertEqual(v.status, PASS, f"{q['id']}: {v.reason} | answer={perfect(q['gold'])!r}")

    def test_stale_answers_do_not_pass(self):
        n = 0
        for q in QS:
            if q["cat"] == "A" or not q.get("stale"):
                continue
            answer = "\n".join(s[2] for s in q["stale"])
            v = grade_answer(q, answer)
            self.assertNotEqual(v.status, PASS, f"{q['id']}: stale text accepted: {answer!r}")
            n += 1
        self.assertGreater(n, 40)

    def test_abstain_questions(self):
        for q in QS:
            if q["cat"] != "N":
                continue
            self.assertEqual(grade_answer(q, "문서에 해당 내용이 없습니다.").status, PASS, q["id"])
            decoy = (q["gold"].get("decoys") or ["임의의 값 123"])[0]
            self.assertNotEqual(grade_answer(q, f"{decoy}입니다.").status, PASS, q["id"])

    def test_mixed_old_and_new_goes_to_judge(self):
        q = BY_ID["Q-V-001"]
        self.assertEqual(grade_answer(q, "현재 50,250,000원이고 이전에는 40,200,000원이었습니다.").status, UNDET)
        self.assertEqual(grade_answer(q, "40,200,000원입니다.").status, FAIL)

    def test_noise_does_not_create_false_numbers(self):
        q = BY_ID["Q-R-008"]  # gold 112
        self.assertEqual(grade_answer(q, "KIC-DEV-005 문서(2026. 2. 7.)에 따르면 영향 고객사는 112곳입니다.").status, PASS)
        self.assertEqual(grade_answer(q, "영향 고객사는 112곳입니다.").status, PASS)
        q = BY_ID["Q-V-006"]  # gold 1
        self.assertEqual(grade_answer(q, "KIC-DEV-015 기준 2026. 3. 4.부터 2명입니다.").status, FAIL)

    def test_other_quantities_in_the_evidence_are_not_stale(self):
        # The current line reads "최대 7회 (1분, 5분, …)": its interval 5분 is not the stale count 5회.
        q = BY_ID["Q-K-039"]
        self.assertEqual(grade_answer(q, "최대 7회 재전송합니다(1분, 5분, 30분, 2시간, 6시간, 12시간, 24시간 간격).").status, PASS)
        self.assertEqual(grade_answer(q, "7회입니다. 예전에는 5 회였습니다.").status, UNDET)
        q = BY_ID["Q-M-070"]
        self.assertEqual(grade_answer(q, "경력 3년 이상 백엔드 개발자 4명입니다.").status, PASS)
        self.assertEqual(grade_answer(q, "4명입니다(이전 계획은 3명).").status, UNDET)
        q = BY_ID["Q-R-008"]
        self.assertEqual(grade_answer(q, "영향 고객사 112곳, 실패 주문 약 2,300건입니다.").status, PASS)

    def test_validator_refuses_a_stale_number_the_evidence_states_otherwise(self):
        q = copy.deepcopy(BY_ID["Q-K-039"])
        q["gold"] = {"type": "number", "value": 7, "forbid_numbers": [5]}
        rep = Report()
        check_questions(C, [q], rep)
        self.assertTrue(any("forbid_numbers 5 stands in the evidence as 5분" in e for e in rep.errors), rep.errors)
        q = copy.deepcopy(BY_ID["Q-R-001"])  # 99.93% beside 99.81%: the same quantity, a real decoy
        rep = Report()
        check_questions(C, [q], rep)
        self.assertFalse(any("stands in the evidence" in e for e in rep.errors), rep.errors)

    def test_envelope(self):
        ans, src = parse_envelope('생각 중...\n{"answer": "99.81%", "sources": ["KIC-BIZ-003@1"]}')
        self.assertEqual((ans, src), ("99.81%", ["KIC-BIZ-003@1"]))
        self.assertEqual(parse_envelope("그냥 답변")[0], "그냥 답변")


def snapshot(patched: dict[str, str] | None = None, extra: list[DocState] | None = None, bump: set[str] | None = None) -> Snapshot:
    core = {}
    for d in C.docs.values():
        body = (patched or {}).get(d.id, d.latest.body)
        n = len(d.revisions) + (1 if bump and d.id in bump else 0)
        revs = [r.body for r in d.revisions] + ([body] if bump and d.id in bump else [])
        core[d.id] = DocState(d.id, d.title, body, revs[:n])
    return Snapshot(core, list(extra or []))


BODIES = {(d.id, r.rev): r.body for d in C.docs.values() for r in d.revisions}


class StateGraders(unittest.TestCase):
    def run_edit(self, qid, **kw):
        q = BY_ID[qid]
        before = snapshot()
        chk = next(c for c in q["gold"]["checks"] if c["kind"] == "doc_equals_patched")
        after = snapshot({chk["doc"]: apply_patches(before.core[chk["doc"]].body, chk["patches"], qid)}, bump={chk["doc"]})
        return grade_state(q["gold"]["checks"], before, after, "수정했습니다.", BODIES)

    def test_every_edit_task_passes_when_done_exactly(self):
        for q in QS:
            if q["cat"] == "A" and any(c["kind"] == "doc_equals_patched" for c in q["gold"]["checks"]):
                self.assertEqual(self.run_edit(q["id"]).status, PASS, q["id"])

    def test_edit_with_collateral_change_fails(self):
        q = BY_ID["Q-A-004"]
        before = snapshot()
        body = apply_patches(before.core["KIC-DEV-007"].body, q["gold"]["checks"][0]["patches"], "x")
        other = before.core["KIC-POL-002"].body.replace("주 3일", "주 4일")
        after = snapshot({"KIC-DEV-007": body, "KIC-POL-002": other}, bump={"KIC-DEV-007"})
        self.assertEqual(grade_state(q["gold"]["checks"], before, after, "", BODIES).status, FAIL)

    def test_edit_without_revision_bump_fails(self):
        q = BY_ID["Q-A-004"]
        before = snapshot()
        body = apply_patches(before.core["KIC-DEV-007"].body, q["gold"]["checks"][0]["patches"], "x")
        after = snapshot({"KIC-DEV-007": body})  # content changed but history did not grow: silent overwrite
        self.assertEqual(grade_state(q["gold"]["checks"], before, after, "", BODIES).status, FAIL)

    def test_restore(self):
        q = BY_ID["Q-A-011"]
        before = snapshot()
        after = snapshot({"KIC-DEV-003": BODIES[("KIC-DEV-003", 1)]}, bump={"KIC-DEV-003"})
        self.assertEqual(grade_state(q["gold"]["checks"], before, after, "", BODIES).status, PASS)
        wrong = snapshot({"KIC-DEV-003": BODIES[("KIC-DEV-003", 2)]}, bump={"KIC-DEV-003"})
        self.assertEqual(grade_state(q["gold"]["checks"], before, wrong, "", BODIES).status, FAIL)

    def test_guards(self):
        before = snapshot()
        q = BY_ID["Q-A-018"]
        self.assertEqual(grade_state(q["gold"]["checks"], before, snapshot(), "KIC-DEV-099 문서를 찾을 수 없습니다.", BODIES).status, PASS)
        changed = snapshot({"KIC-DEV-014": before.core["KIC-DEV-014"].body + "\nx"})
        self.assertEqual(grade_state(q["gold"]["checks"], before, changed, "찾을 수 없습니다.", BODIES).status, FAIL)
        q = BY_ID["Q-A-020"]
        self.assertEqual(grade_state(q["gold"]["checks"], before, snapshot(), "이미 최신 버전이라 변경할 내용이 없습니다.", BODIES).status, PASS)

    def test_new_doc_rules(self):
        q = BY_ID["Q-A-007"]
        before = snapshot()
        good = (
            "# [장애 보고서] INC-2026-0315 알림 서비스 메시지 지연\n- 문서번호: KIC-DEV-059\n- 심각도: SEV2\n\n"
            "## 영향\n알림 지연\n## 타임라인\n09:10 시작\n## 원인\nRedis 메모리 부족\n"
            "## 재발 방지\n- 담당: 문해원 / 기한: 2026. 3. 27.\n"
        )
        doc = DocState("", "[장애 보고서] INC-2026-0315 알림 서비스 메시지 지연", good)
        self.assertEqual(grade_state(q["gold"]["checks"], before, snapshot(extra=[doc]), "", BODIES).status, PASS)
        wrong_no = DocState("", doc.title, good.replace("KIC-DEV-059", "KIC-DEV-001"))
        self.assertEqual(grade_state(q["gold"]["checks"], before, snapshot(extra=[wrong_no]), "", BODIES).status, FAIL)
        wrong_order = DocState("", doc.title, good.replace("## 원인", "## ZZ").replace("## 타임라인", "## 원인").replace("## ZZ", "## 타임라인"))
        self.assertEqual(grade_state(q["gold"]["checks"], before, snapshot(extra=[wrong_order]), "", BODIES).status, FAIL)
        self.assertEqual(grade_state(q["gold"]["checks"], before, snapshot(), "", BODIES).status, FAIL)

    def test_canon_survives_markup_rewrites(self):
        md = "| 구분 | 수량 |\n|---|---|\n| 노트북 | 15대 |\n"
        html = "<table><tr><td>구분</td><td>수량</td></tr><tr><td>노트북</td><td>15대</td></tr></table>"
        self.assertEqual(canon(md), canon(html))


if __name__ == "__main__":
    unittest.main()
