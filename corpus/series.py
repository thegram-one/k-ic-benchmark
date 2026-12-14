"""Deterministic generator for two document series.

    python corpus/series.py

writes  corpus/docs/series.md        (12 weekly meeting minutes, 12 customer contract summaries)
        corpus/revisions_series.py   (their revisions)

Weekly minutes (KIC-BIZ-030..041) fill the gaps around the hand-written minutes of
2026-03-03, 03-10 and 03-17. Contract summaries (KIC-CUS-024..035) are derived from the
rows of the customer ledger (KIC-CUS-023, as of 2026-01-31), so plan, users, fee and
expiry always agree with it.
"""
from __future__ import annotations

import datetime as dt
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from ledgers import customer_rows, fee, money  # noqa: E402

WD = "월화수목금토일"


def fdate(d: dt.date, wd: bool = False) -> str:
    return f"{d.year}. {d.month}. {d.day}." + (f"({WD[d.weekday()]})" if wd else "")


# ----------------------------------------------------------------------------- weekly minutes

BASE = ["강태오", "윤서아", "임지후", "문해원", "장하온", "홍서진"]
WRITERS = ["장하온", "홍서진", "윤서아", "임지후", "문해원"]
D = dt.date
# (date, sprint, kind, done, plan, coverage)
MEETINGS = [
    (D(2026, 1, 6), 20, "mid", 31, 68, 57),
    (D(2026, 1, 13), 20, "retro", 64, 68, 57),
    (D(2026, 1, 20), 21, "mid", 36, 70, 58),
    (D(2026, 1, 27), 21, "retro", 66, 70, 59),
    (D(2026, 2, 3), 22, "mid", 33, 72, 60),
    (D(2026, 2, 10), 22, "retro", 58, 72, 60),
    (D(2026, 2, 17), 23, "mid", 35, 68, 61),
    (D(2026, 2, 24), 23, "retro", 65, 68, 62),
    (D(2026, 3, 24), 25, "retro", 60, 66, 64),
    (D(2026, 3, 31), 26, "mid", 39, 70, 65),
    (D(2026, 4, 7), 26, "retro", 67, 70, 66),
    (D(2026, 4, 14), 27, "mid", 30, 68, 67),
]
SPECIAL = {
    D(2026, 1, 6): ["신규 채용 8명의 입사 일정(2026. 3. 2.과 2026. 3. 16.)을 공유하고 멘토 후보를 취합함."],
    D(2026, 1, 13): ["INC-2026-0112 결제 정산 배치 지연의 원인 분석 결과를 공유함. 재발 방지 담당은 윤서아로 하고 기한은 2026. 2. 13.로 함."],
    D(2026, 1, 20): ["2026년 1분기 보안 점검 일정(2026. 2. 23. ~ 2026. 3. 6.)을 공유함. 점검자는 배건우임."],
    D(2026, 1, 27): ["다온플로우 v3.7.4를 2026. 1. 28.(수)에 릴리스함."],
    D(2026, 2, 3): ["ADR-012(로그·메트릭 수집 스택)를 2026. 2. 3.자로 제안함. 결정자는 서민재 CTO임."],
    D(2026, 2, 10): [
        "INC-2026-0207 롤백(v3.7.4) 후속으로 릴리스 체크리스트에 쿼리 실행 계획 점검을 추가함. (담당: 장하온, 기한: 2026. 2. 20.)",
        "카나리 배포는 5%로 시작하도록 변경함.",
    ],
    D(2026, 2, 17): ["다온플로우 v3.8.0 릴리스를 2026. 2. 19.(목)로 확정함."],
    D(2026, 2, 24): ["다온플로우 v3.8.1(CSV 업로드 진행률 수정)을 2026. 2. 26.(목)에 릴리스함."],
    D(2026, 3, 24): [
        "다온플로우 v3.9.0 코드 프리즈는 오늘(2026. 3. 24.)부터 적용함. 릴리스는 2026. 3. 26.(목) 예정임.",
        "PostgreSQL 16 리허설(2026. 3. 28.) 준비 상태를 점검함. (담당: 문해원)",
    ],
    D(2026, 3, 31): [
        "다온플로우 v3.9.0 코드 프리즈는 오늘(2026. 3. 31.)부터 적용하고 릴리스는 2026. 4. 2.(목)로 함.",
        "INC-2026-0324 재발 방지로 재시도 간격을 지수 백오프(1초, 2초, 4초)로 바꿈. (담당: 탁도현, 기한: 2026. 4. 17.)",
    ],
    D(2026, 4, 7): [
        "다온플로우 v3.9.0 릴리스(2026. 4. 2.) 회고를 진행함. 배포 후 오류율 상승은 없었음.",
        "PostgreSQL 16 본 전환은 2026. 4. 18.(토) 02:00에 진행하고 롤백 판단자는 문해원으로 함.",
    ],
    D(2026, 4, 14): ["PostgreSQL 16 본 전환 전 최종 점검 항목을 공유함. (담당: 문해원)"],
}
DELAY = ["재고 동기화 배치 최적화", "알림 서비스 재시도 로직", "엑셀 업로드 검증 공통화", "주문 목록 쿼리 인덱스 정비", "모바일 앱 오프라인 동기화 설계", "오픈API v3 스키마 정리", "대시보드 위젯 렌더링 개선", "정산 리포트 포맷 변경"]
ACTIONS = ["릴리스 노트 초안 작성", "런북 갱신", "부하 시험 시나리오 작성", "알림 임계값 점검", "DB 인덱스 점검 보고", "온콜 인수인계 문서 갱신", "코드 리뷰 가이드 개정", "스테이징 데이터 마스킹 점검"]


def _pool_items(rng: random.Random, d: dt.date, cov: int) -> list[str]:
    who = lambda: rng.choice(BASE)  # noqa: E731
    pool = [
        lambda: f"코드 리뷰 평균 응답 시간 목표를 {rng.choice([4, 5, 6])}시간으로 설정함.",
        lambda: f"스테이징 환경 점검은 매주 {rng.choice('화수목')}요일 {rng.choice([10, 11, 14, 15])}:00에 수행함. (담당: {who()})",
        lambda: f"온콜 교대 인수인계 체크리스트에 항목 {rng.randint(2, 5)}개를 추가함.",
        lambda: f"장애 대응 훈련을 {fdate(_next_weekday(d, rng.randint(6, 12)), True)}에 진행함. (담당: {who()})",
        lambda: f"알림 서비스 큐 적체 알람 임계값을 {rng.choice([300, 500, 800])}건으로 조정함.",
        lambda: f"테스트 코드 리뷰 시간을 스프린트당 {rng.choice([2, 3, 4])}시간 확보함.",
    ]
    rng.shuffle(pool)
    return [f() for f in pool[:2]] + [f"테스트 커버리지는 현재 {cov}%임."]


def _next_weekday(d: dt.date, add: int) -> dt.date:
    x = d + dt.timedelta(days=add)
    while x.weekday() >= 5:
        x += dt.timedelta(days=1)
    return x


def meeting_doc(n: int, m: tuple) -> tuple[str, dict]:
    d, sprint, kind, done, plan, cov = m
    rng = random.Random(f"weekly-{d.isoformat()}")
    doc_id = f"KIC-BIZ-{n:03d}"
    members = BASE + (["탁도현"] if d >= D(2026, 3, 24) else [])
    writer = WRITERS[(n - 30) % len(WRITERS)]
    start = rng.choice([10])
    minutes = rng.choice([35, 40, 45, 50])
    end = dt.datetime(2026, 1, 1, start, 0) + dt.timedelta(minutes=minutes)
    if kind == "mid":
        head = f"## 스프린트 중간 점검 (Sprint {sprint})\n- 완료 스토리 포인트 {done} / 계획 {plan} (진행률 {round(done / plan * 100)}%)\n- 지연 항목: {rng.choice(DELAY)}"
    else:
        a, b = rng.sample(DELAY, 2)
        head = f"## 스프린트 회고 (Sprint {sprint})\n- 완료 스토리 포인트 {done} / 계획 {plan}\n- 이월 항목: {a}, {b}"
    items = SPECIAL.get(d, []) + _pool_items(rng, d, cov)
    items = items[:4]
    disc = "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))
    acts = rng.sample(ACTIONS, 2)
    rows = []
    for a in acts:
        due = _next_weekday(d, rng.choice([3, 4, 7]))
        rows.append((a, rng.choice(BASE), fdate(due)))
    table = "\n".join(f"| {a} | {w} | {due} |" for a, w, due in rows)
    body = f"""<!-- kicb:doc id="{doc_id}" domain="biz" kind="회의록" -->
# [회의록] 플랫폼개발팀 주간 회의 ({fdate(d)})
- 문서번호: {doc_id}
- 일시: {fdate(d, True)} 10:00~{end.hour:02d}:{end.minute:02d}
- 참석: {", ".join(members)}
- 작성: {writer}

{head}

## 논의 사항
{disc}

## 액션 아이템
| 항목 | 담당 | 기한 |
|---|---|---|
{table}
<!-- kicb:end -->
"""
    return body, {"id": doc_id, "date": d, "rows": rows, "done": done, "plan": plan, "special": SPECIAL.get(d, [])}


# ----------------------------------------------------------------------------- contracts

SECTOR = {"식품": "식품 제조", "물산": "무역업", "유통": "유통업", "전자": "전자부품 제조", "화학": "화학 제조", "정밀": "정밀 부품 제조", "메디칼": "의료기기 유통", "로지스": "물류업", "상사": "도매업", "산업": "산업재 제조", "패키징": "포장재 제조", "푸드": "식품 가공"}
REGION = ["경기 안산", "경기 화성", "충남 천안", "경남 김해", "부산", "대구", "인천", "서울", "충북 청주", "경기 평택", "전북 전주", "광주"]
SLA = {"스타터": "99.0%", "프로": "99.5%", "엔터프라이즈": "99.9%"}


def contract_selection() -> list[tuple]:
    rows = [r for r in customer_rows() if r[0] not in ("가온식품㈜", "청솔유통㈜")]
    pick: list[tuple] = []
    for plan, k in (("엔터프라이즈", 3), ("프로", 5), ("스타터", 4)):
        pool = [r for r in rows if r[1] == plan]
        if plan == "스타터":
            sj = [r for r in pool if r[0] == "세진전자㈜"]
            rest = [r for r in pool if r[0] != "세진전자㈜"][: k - 1]
            pool = sj + rest
        else:
            pool = pool[:k]
        pick += pool
    pick.sort(key=lambda r: r[0])
    return pick


def contract_doc(n: int, r: tuple) -> tuple[str, dict]:
    name, plan, users, exp = r
    rng = random.Random(f"contract-{name}")
    doc_id = f"KIC-CUS-{n:03d}"
    start = exp + dt.timedelta(days=1)
    start = dt.date(start.year - 1, start.month, start.day)
    suffix = next(s for s in SECTOR if name.replace("㈜", "").endswith(s))
    notice = 60 if plan == "엔터프라이즈" else 30
    sales = rng.choice(["고은채", "소하준"])
    cs = rng.choice(["남주원", "가은서"])
    body = f"""<!-- kicb:doc id="{doc_id}" domain="cus" kind="계약요약" -->
# [계약 요약] {name} 다온플로우 이용 계약
- 문서번호: {doc_id}
- 고객사: {name} ({SECTOR[suffix]}, {rng.choice(REGION)})
- 담당 영업: {sales} / 담당 CS: {cs}
- 계약 기간: {fdate(start)} ~ {fdate(exp)} (12개월)
- 플랜: {plan}
- 사용자 수: {users}명
- 월 이용료: {money(fee(plan, users))} (부가세 별도)
- 자동 갱신: 계약 만료 {notice}일 전까지 해지 통보가 없으면 동일 조건으로 12개월 자동 갱신됨.
- SLA: 월 가용률 {SLA[plan]}
<!-- kicb:end -->
"""
    return body, {"id": doc_id, "name": name, "cs": cs, "plan": plan}


def main() -> None:
    out_docs: list[str] = []
    rev: list[str] = [
        '"""Generated by corpus/series.py — do not edit by hand."""',
        "R = {}",
        "",
        "def add(doc, rev, kind, note, *patches):",
        "    R.setdefault(doc, []).append({\"rev\": rev, \"kind\": kind, \"note\": note, \"patches\": [{\"find\": p[0], \"replace\": p[1]} for p in patches]})",
        "",
    ]
    infos = {}
    for i, m in enumerate(MEETINGS):
        body, info = meeting_doc(30 + i, m)
        out_docs.append(body)
        infos[m[0]] = info

    def row_text(a, w, due):
        return f"| {a} | {w} | {due} |"

    def shift(info, idx, add_days=7):
        a, w, due = info["rows"][idx]
        y, mo, dd = (int(x) for x in due.rstrip(".").split(". "))
        nd = dt.date(y, mo, dd) + dt.timedelta(days=add_days)
        return row_text(a, w, due), row_text(a, w, fdate(nd))

    def addrev(doc, rev_no, kind, note, *pairs):
        ps = ", ".join(f"({f!r}, {r!r})" for f, r in pairs)
        rev.append(f"add({doc!r}, {rev_no}, {kind!r}, {note!r}, {ps})")

    i = infos
    f, r = shift(i[D(2026, 1, 13)], 0)
    addrev(i[D(2026, 1, 13)]["id"], 2, "value_update", "액션 아이템 기한 연장", (f, r))
    inf = i[D(2026, 1, 27)]
    addrev(inf["id"], 2, "value_update", "완료 스토리 포인트 정정", (f"완료 스토리 포인트 {inf['done']} / 계획 {inf['plan']}", f"완료 스토리 포인트 {inf['done'] + 2} / 계획 {inf['plan']}"))
    inf = i[D(2026, 2, 10)]
    a, w, due = inf["rows"][0]
    w2 = "임지후" if w != "임지후" else "홍서진"
    addrev(inf["id"], 2, "value_update", "액션 아이템 담당자 변경", (row_text(a, w, due), row_text(a, w2, due)))
    inf = i[D(2026, 2, 24)]
    addrev(inf["id"], 2, "value_update", "완료 스토리 포인트 정정", (f"완료 스토리 포인트 {inf['done']} / 계획 {inf['plan']}", f"완료 스토리 포인트 {inf['done'] - 3} / 계획 {inf['plan']}"))
    inf = i[D(2026, 3, 24)]
    addrev(inf["id"], 2, "value_update", "릴리스 연기에 맞춰 코드 프리즈 문구를 정정함",
           ("다온플로우 v3.9.0 코드 프리즈는 오늘(2026. 3. 24.)부터 적용함. 릴리스는 2026. 3. 26.(목) 예정임.",
            "다온플로우 v3.9.0 코드 프리즈는 2026. 3. 24.부터 적용하기로 했으나 릴리스가 2026. 4. 2.(목)로 연기되어 2026. 3. 31.(화)로 변경함."))
    f, r = shift(i[D(2026, 4, 7)], 1, 7)
    addrev(i[D(2026, 4, 7)]["id"], 2, "value_update", "액션 아이템 기한 연장", (f, r))

    # contracts
    sel = contract_selection()
    for k, row in enumerate(sel):
        body, info = contract_doc(24 + k, row)
        out_docs.append(body)
        if row[0] == "세진전자㈜":
            addrev(info["id"], 2, "status_change", "계약 만료 후 갱신하지 않아 해지 처리",
                   ("- SLA: 월 가용률 99.0%", "- SLA: 월 가용률 99.0%\n- 상태: 해지 (2026. 3. 31. 만료, 갱신하지 않음)"))
        elif k in (0, 3, 6, 9):
            new = "가은서" if info["cs"] == "남주원" else "남주원"
            addrev(info["id"], 2, "value_update", "담당 CS 변경", (f"담당 CS: {info['cs']}", f"담당 CS: {new}"))
    (HERE / "docs" / "series.md").write_text("\n".join(out_docs), encoding="utf-8")
    (HERE / "revisions_series.py").write_text("\n".join(rev) + "\n", encoding="utf-8")
    print("meetings", len(MEETINGS), "contracts", len(sel), "revisions", sum(1 for x in rev if x.startswith("add(")))


if __name__ == "__main__":
    main()
