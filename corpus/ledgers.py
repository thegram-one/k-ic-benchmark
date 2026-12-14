"""Deterministic generator for the two long reference ledgers.

    python corpus/ledgers.py

writes  corpus/docs/ledger.md        (KIC-DEV-030 deployment log, KIC-CUS-023 customer ledger)
        corpus/revisions_ledger.py   (their revisions)

The outputs are committed; this script exists so every row is reproducible and the
monthly counts, price formulas and totals are computed, never typed by hand.
"""
from __future__ import annotations

import datetime as dt
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
WD = "월화수목금토일"


def fdate(d: dt.date) -> str:
    return f"{d.year}. {d.month}. {d.day}.({WD[d.weekday()]})"


def money(n: int) -> str:
    return f"{n:,}원"


# ----------------------------------------------------------------------------- DEV-030

SERVICES = {
    "order-api": ["주문 목록 조회 성능 개선", "주문 취소 API 오류 수정", "주문 상태 전이 검증 강화", "주문 엑셀 내보내기 개선", "배송지 검증 로직 수정"],
    "inventory-api": ["재고 조정 멱등성 처리 보강", "안전재고 알림 기준 수정", "재고 실사 일괄 등록 API 개선", "창고 코드 검증 추가", "재고 조회 응답 필드 정리"],
    "notification-svc": ["알림 템플릿 렌더링 오류 수정", "이메일 발송 재시도 로직 개선", "수신자 다중 등록 지원", "발송 이력 조회 최적화", "SMS 연동 타임아웃 조정"],
    "billing-batch": ["정산 배치 쿼리 튜닝", "정산 리포트 포맷 수정", "배치 락 타임아웃 조정", "세금계산서 필드 보강", "정산 재실행 가드 추가"],
    "web-console": ["대시보드 위젯 레이아웃 수정", "알림 설정 화면 개선", "목록 필터 상태 유지", "엑셀 업로드 진행률 표시 개선", "권한 관리 화면 문구 수정"],
    "auth-svc": ["토큰 갱신 오류 수정", "세션 만료 처리 개선", "관리자 콘솔 로그인 보안 강화", "OAuth 클라이언트 관리 개선", "로그인 실패 잠금 로직 수정"],
    "report-svc": ["월간 리포트 생성 속도 개선", "리포트 CSV 인코딩 수정", "통계 쿼리 레플리카 이전", "리포트 예약 발송 오류 수정", "차트 집계 오류 수정"],
}
MONTH_COUNTS = {1: 18, 2: 23, 3: 22}
# (date, "HH:MM", target, content, deployer, result): releases and the INC-2026-0207 rollback
SPECIAL = [
    (dt.date(2026, 1, 28), "11:00", "다온플로우 전체", "v3.7.4 릴리스", "문해원", "성공"),
    (dt.date(2026, 2, 7), "22:49", "order-api", "v3.7.4 롤백 (INC-2026-0207)", "윤서아", "롤백"),
    (dt.date(2026, 2, 19), "11:00", "다온플로우 전체", "v3.8.0 릴리스", "문해원", "성공"),
    (dt.date(2026, 2, 26), "11:00", "다온플로우 전체", "v3.8.1 릴리스", "문해원", "성공"),
]


def deploy_rows() -> list[tuple]:
    rng = random.Random(20260331)
    rows: list[tuple] = list(SPECIAL)
    for month, count in MONTH_COUNTS.items():
        n = count - sum(1 for s in SPECIAL if s[0].month == month)
        days = [d for i in range(1, 32) if (d := _safe(2026, month, i)) and d.weekday() < 5]
        if month == 3:
            days = [d for d in days if d >= dt.date(2026, 3, 2)]
        used: dict[dt.date, int] = {}
        for _ in range(n):
            while True:
                d = rng.choice(days)
                if used.get(d, 0) < 2:
                    used[d] = used.get(d, 0) + 1
                    break
            hour = rng.randint(10, 13 if d.weekday() == 4 else 16)
            minute = rng.choice((0, 10, 20, 30, 40, 50))
            svc = rng.choice(list(SERVICES))
            content = rng.choice(SERVICES[svc])
            pool = ["문해원", "윤서아", "홍서진", "임지후"] + (["탁도현"] if d >= dt.date(2026, 3, 9) else [])
            rows.append((d, f"{hour:02d}:{minute:02d}", svc, content, rng.choice(pool), "성공"))
    rows.sort(key=lambda r: (r[0], r[1]))
    return rows


def _safe(y: int, m: int, d: int):
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def deploy_row_text(i: int, r: tuple) -> str:
    d, t, svc, content, who, result = r
    return f"| DEP-{i:03d} | {fdate(d)} {t} | {svc} | {content} | {who} | {result} |"


def deploy_doc() -> tuple[str, list[str]]:
    rows = deploy_rows()
    lines = [deploy_row_text(i, r) for i, r in enumerate(rows, 1)]
    by_month = {m: sum(1 for r in rows if r[0].month == m) for m in (1, 2, 3)}
    assert by_month == MONTH_COUNTS, by_month
    body = f"""<!-- kicb:doc id="KIC-DEV-030" domain="dev" kind="로그" -->
# [로그] 2026년 1분기 프로덕션 배포 이력
- 문서번호: KIC-DEV-030
- 작성: 문해원 (플랫폼개발팀)
- 기준일: 2026. 3. 31.(화)
- 집계 기준: 월간 업무보고의 프로덕션 배포 횟수와 같음. (롤백도 1건으로 셈)

## 월별 건수
| 월 | 건수 |
|---|---|
| 1월 | {by_month[1]}건 |
| 2월 | {by_month[2]}건 |
| 3월 | {by_month[3]}건 |
| 합계 | {sum(by_month.values())}건 |

## 배포 목록
| 번호 | 배포 일시 | 대상 | 내용 | 배포자 | 결과 |
|---|---|---|---|---|---|
""" + "\n".join(lines) + "\n<!-- kicb:end -->\n"
    return body, lines


# ----------------------------------------------------------------------------- CUS-023

PREFIX = ["한빛", "세진", "동명", "태성", "미르", "보람", "선우", "유성", "누리", "하늘", "대한", "삼정", "정원", "청운", "해솔", "백두", "금강", "진성", "우람", "도담", "새론", "아람", "두레", "가람", "다솜", "은하", "푸른", "한울", "나래", "지온"]
SUFFIX = ["식품", "물산", "유통", "전자", "화학", "정밀", "메디칼", "로지스", "상사", "산업", "패키징", "푸드"]
FEE = {"스타터": (150_000, 5, 20_000), "프로": (450_000, 10, 25_000), "엔터프라이즈": (1_500_000, 50, 15_000)}


def fee(plan: str, users: int) -> int:
    base, inc, per = FEE[plan]
    return base + max(0, users - inc) * per


def month_end(y: int, m: int) -> dt.date:
    return (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))


def customer_rows() -> list[tuple]:
    rng = random.Random(20260131)
    names: set[str] = set()
    while len(names) < 34:
        names.add(rng.choice(PREFIX) + rng.choice(SUFFIX))
    names = sorted(names)
    plans = ["스타터"] * 12 + ["프로"] * 16 + ["엔터프라이즈"] * 6
    rng.shuffle(plans)
    rows: list[tuple] = [("가온식품㈜", "프로", 40, month_end(2026, 2)), ("청솔유통㈜", "스타터", 8, month_end(2026, 8))]
    for name, plan in zip(names, plans):
        users = {"스타터": rng.randint(5, 10), "프로": rng.randint(10, 45), "엔터프라이즈": rng.randint(50, 80)}[plan]
        y, m = rng.choice([(2026, mm) for mm in range(2, 13)] + [(2027, 1)])
        rows.append((name + "㈜", plan, users, month_end(y, m)))
    rows.sort(key=lambda r: r[0])
    return rows


def cust_row_text(i: int, r: tuple) -> str:
    name, plan, users, exp = r
    return f"| C-{i:03d} | {name} | {plan} | {users}명 | {money(fee(plan, users))} | {exp.year}. {exp.month}. {exp.day}. |"


def cust_total(rows: list[tuple]) -> str:
    return f"| 합계 | | | {sum(r[2] for r in rows)}명 | {money(sum(fee(r[1], r[2]) for r in rows))} | |"


def customer_doc():
    rows = customer_rows()
    lines = [cust_row_text(i, r) for i, r in enumerate(rows, 1)]
    body = f"""<!-- kicb:doc id="KIC-CUS-023" domain="cus" kind="목록" -->
# [목록] 고객사 계약 현황
- 문서번호: KIC-CUS-023
- 작성: 남주원 (고객성공팀)
- 기준일: 2026. 1. 31.(토)
- 고객사 수: {len(rows)}곳
- 월 이용료는 요금표(KIC-CUS-009) 기준으로 산정한 부가세 별도 금액임.

| 번호 | 고객사 | 플랜 | 사용자 수 | 월 이용료 | 계약 만료일 |
|---|---|---|---|---|---|
""" + "\n".join(lines) + "\n" + cust_total(rows) + "\n<!-- kicb:end -->\n"
    return body, rows, lines


def main() -> None:
    dbody, dlines = deploy_doc()
    cbody, crows, clines = customer_doc()
    (HERE / "docs" / "ledger.md").write_text(dbody + "\n" + cbody, encoding="utf-8")

    # ---- revisions
    rows = deploy_rows()
    feb = [i for i, r in enumerate(rows, 1) if r[0].month == 2 and r[5] == "성공" and r[4] != "문해원"]
    mar = [i for i, r in enumerate(rows, 1) if r[0].month == 3]
    i1, i2 = feb[len(feb) // 2], mar[len(mar) // 3]

    def swap(i: int, who: str) -> tuple[str, str]:
        r = rows[i - 1]
        return deploy_row_text(i, r), deploy_row_text(i, r[:4] + (who, r[5]))

    new1 = "임지후" if rows[i1 - 1][4] != "임지후" else "홍서진"
    new2 = "윤서아" if rows[i2 - 1][4] != "윤서아" else "문해원"
    out = ['"""Generated by corpus/ledgers.py — do not edit by hand."""', "R = {}", "",
           "def add(doc, rev, kind, note, *patches):",
           "    R.setdefault(doc, []).append({\"rev\": rev, \"kind\": kind, \"note\": note, \"patches\": [{\"find\": p[0], \"replace\": p[1]} for p in patches]})", ""]
    a, b = swap(i1, new1)
    out.append(f'add("KIC-DEV-030", 2, "value_update", "DEP-{i1:03d} 배포자 정정", ({a!r}, {b!r}))')
    a, b = swap(i2, new2)
    out.append(f'add("KIC-DEV-030", 3, "value_update", "DEP-{i2:03d} 배포자 정정", ({a!r}, {b!r}))')

    # customers: rev2 = 가온식품 renewal (55명); rev3 = 가온식품 60명 and one termination
    base = list(crows)
    k = next(i for i, r in enumerate(base) if r[0] == "가온식품㈜")
    r2 = list(base)
    r2[k] = ("가온식품㈜", "프로", 55, dt.date(2027, 2, 28))
    r3 = list(r2)
    r3[k] = ("가온식품㈜", "프로", 60, dt.date(2027, 2, 28))
    term = next(i for i, r in enumerate(base) if r[3] == dt.date(2026, 3, 31) and r[0] not in ("가온식품㈜", "청솔유통㈜"))
    if base[term][3] != dt.date(2026, 3, 31):
        term = next(i for i, r in enumerate(base) if r[0] not in ("가온식품㈜", "청솔유통㈜"))
    removed = r3.pop(term)
    num = {r[0]: i for i, r in enumerate(base, 1)}
    row_old = cust_row_text(k + 1, base[k])
    row_mid = cust_row_text(k + 1, r2[k])
    row_new = cust_row_text(k + 1, r3[k if k < term else k - 1])
    rm_row = "\n" + cust_row_text(term + 1, removed)
    out.append(
        'add("KIC-CUS-023", 2, "value_update", "가온식품㈜ 갱신(55명) 반영",\n'
        f"    ({row_old!r}, {row_mid!r}),\n"
        f"    ({cust_total(base)!r}, {cust_total(r2)!r}),\n"
        f"    ({'- 기준일: 2026. 1. 31.(토)'!r}, {'- 기준일: 2026. 3. 2.(월) (가온식품㈜ 갱신 반영)'!r}))"
    )
    out.append(
        'add("KIC-CUS-023", 3, "value_update", "가온식품㈜ 증원(60명)과 고객사 1곳 해지 반영",\n'
        f"    ({row_mid!r}, {row_new!r}),\n"
        f"    ({rm_row!r}, ''),\n"
        f"    ({cust_total(r2)!r}, {cust_total(r3)!r}),\n"
        f"    ({f'- 고객사 수: {len(base)}곳'!r}, {f'- 고객사 수: {len(r3)}곳'!r}),\n"
        f"    ({'- 기준일: 2026. 3. 2.(월) (가온식품㈜ 갱신 반영)'!r}, {'- 기준일: 2026. 4. 1.(수) (가온식품㈜ 증원, 고객사 1곳 해지 반영)'!r}))"
    )
    (HERE / "revisions_ledger.py").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("deploy rows", len(rows), "customers", len(base), "->", len(r3), "terminated:", removed[0])
    print("DEP edits", i1, rows[i1 - 1][4], "->", new1, "|", i2, rows[i2 - 1][4], "->", new2)


if __name__ == "__main__":
    main()
