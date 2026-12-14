<!-- kicb:ext pre -->
## 개요
`GET /v2/orders`는 고객사가 자기 주문을 목록으로 내려받는 읽기 전용 API임. 호출한 클라이언트가 속한 고객사의 주문만 보이며, 다른 고객사의 주문은 파라미터를 어떻게 주어도 응답에 나오지 않음. 목록은 주문 생성 시각의 역순, 곧 최신 주문이 먼저 오도록 정렬되고 한 번에 한 페이지씩 커서로 이어서 읽음.

주요 사용처는 다음과 같음.
- 고객사 ERP나 WMS가 신규 주문을 주기적으로 끌어가는 증분 동기화
- 출고 지연 주문처럼 상태별 현황을 뽑는 내부 대시보드
- 월 마감 전 기간별 주문 대조

주문을 만들거나 상태를 바꾸는 API는 각각 KIC-DEV-049, KIC-DEV-050에 있음. 주문 생성과 출고를 실시간으로 알아야 한다면 이 API를 짧은 주기로 반복 호출하기보다 웹훅(KIC-DEV-024)을 받는 편이 효율적임.

## 호출 흐름과 헤더
1. 액세스 토큰을 발급받음. 방법은 오픈API 인증 가이드(KIC-DEV-009)를 따름.
2. 조회 조건을 정해 첫 페이지를 호출함. 이때 `cursor`는 보내지 않음.
3. 응답에 `next_cursor`가 있으면 그 값을 `cursor`로 넣어 다음 페이지를 호출하고, 값이 없을 때까지 반복함.

| 헤더 | 필수 | 용도 |
|---|---|---|
| `Authorization` | 예 | 발급받은 토큰을 `Bearer` 방식으로 전달 |
| `Accept` | 아니오 | `application/json`만 지원하며 생략해도 같은 응답 |
| `X-Request-Id` | 아니오 | 호출 추적용 값. 보내지 않으면 서버가 만들어 응답 헤더로 돌려줌 |

이 API를 쓰려면 클라이언트에 `orders.read` scope가 있어야 하며, scope는 고객성공팀을 통해 요청함(KIC-DEV-045).

<!-- kicb:ext after="## 요청 파라미터" -->
### 파라미터 상세 규칙
- `status`는 값을 하나만 지정할 수 있고 대소문자를 구분함. 생략하면 모든 상태의 주문이 나옴. 정의되지 않은 값은 400으로 거절함.
- `from`과 `to`는 주문 생성일을 기준으로 거름. 두 값은 각각 따로 써도 되고, 함께 쓸 때 `from`이 `to`보다 늦으면 400으로 거절함. 날짜 경계를 해석하는 기준 시간대는 릴리스 노트의 Breaking change 항목으로 안내하므로, 업그레이드 때마다 확인해야 함.
- 페이지 크기는 `limit` 쿼리 파라미터로 줄 수 있고, 생략하면 기본값이 적용됨. 허용 범위를 벗어난 값은 조용히 보정하지 않고 400으로 거절함.
- 정의되지 않은 쿼리 파라미터는 무시하지 않고 400으로 거절함. 오타로 조건이 빠진 채 전체 목록이 내려오는 일을 막기 위함임.

### 커서 페이지네이션 동작
`cursor`는 서버가 만들어 주는 불투명한 문자열이며 클라이언트가 해석하거나 조합하면 안 됨. 내부적으로는 마지막으로 내려준 주문의 생성 시각과 주문 번호를 담고 있어서, 페이지를 넘기는 사이에 새 주문이 생겨도 이미 읽은 구간이 밀리거나 겹치지 않음.

| 상황 | 동작 |
|---|---|
| 마지막 페이지 | `next_cursor`가 `null`이며 `items`가 빈 배열일 수도 있음 |
| 페이지 사이에 새 주문 생성 | 새 주문은 최신 쪽에 쌓이므로 이어 읽는 구간에는 나타나지 않음 |
| 페이지 사이에 주문 상태 변경 | 다음 페이지에서는 변경된 상태로 보임. 상태 필터로 읽는 중이면 목록에서 빠질 수 있음 |
| 커서 유효 시간 초과 | 400, 코드 `INVALID_CURSOR`. 처음부터 다시 읽어야 함 |
| 조건을 바꾸고 이전 커서 사용 | 400, 코드 `INVALID_CURSOR`. 커서는 만들어진 조회 조건에만 쓸 수 있음 |

<!-- kicb:ext after="## 요청 예시" -->
### 요청 예시 모음
상태와 기간을 함께 걸고 페이지 크기를 줄여 호출하는 예시임.

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "https://api.daonflow.example/v2/orders?status=SHIPPED&from=2026-03-02&to=2026-03-08&limit=20"
```

앞 호출의 응답에서 받은 `next_cursor`를 이어 붙이는 두 번째 호출은 아래와 같음. 조건 파라미터는 첫 호출과 똑같이 유지해야 함.

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "https://api.daonflow.example/v2/orders?status=SHIPPED&from=2026-03-02&to=2026-03-08&limit=20&cursor=eyJ0IjoiMjAyNjAzMDdUMDkwMDAwWiIsImkiOiJPUkQtMjAyNjAzMDctMDQxMiJ9"
```

<!-- kicb:ext after="## 응답" -->
### 응답 본문 구조
```json
{
  "items": [
    {
      "order_id": "ORD-20260307-0412",
      "status": "SHIPPED",
      "customer_id": "CUS-2087",
      "warehouse_id": "WH-002",
      "line_count": 3,
      "total_qty": 42,
      "created_at": "2026-03-07T09:12:44+09:00",
      "updated_at": "2026-03-07T15:30:02+09:00"
    }
  ],
  "next_cursor": "eyJ0IjoiMjAyNjAzMDdUMDkwMDAwWiIsImkiOiJPUkQtMjAyNjAzMDctMDQxMiJ9"
}
```

| 필드 | 설명 |
|---|---|
| items[].order_id | 주문 식별자. 상태 변경 호출(KIC-DEV-050)의 경로에서 같은 값을 씀 |
| items[].status | 현재 주문 상태 |
| items[].customer_id | 주문을 낸 고객 식별자 |
| items[].warehouse_id | 출고를 맡은 창고 식별자 |
| items[].line_count | 주문 품목 줄 수 |
| items[].total_qty | 주문 전체 수량의 합 |
| items[].created_at, updated_at | 생성·마지막 변경 시각. 오프셋을 포함한 ISO 8601 형식 |
| next_cursor | 다음 페이지 커서. 마지막 페이지이면 `null` |

응답 헤더에는 `X-Request-Id`가 항상 들어가고, 호출 한도와 관련해 남은 호출 횟수와 한도가 초기화되는 시각이 함께 내려감. 새 필드는 하위 호환을 해치지 않는 변경으로 추가될 수 있으므로 모르는 필드는 무시해야 함.

### 오류 응답
```json
{
  "error": {
    "code": "INVALID_CURSOR",
    "message": "커서가 만료되었거나 조회 조건과 맞지 않음",
    "request_id": "req_01J2F8K3T9"
  }
}
```

| HTTP | 코드 | 상황 | 클라이언트 조치 |
|---|---|---|---|
| 400 | `INVALID_STATUS` | 정의되지 않은 상태 값 | 값을 고쳐 호출 |
| 400 | `INVALID_DATE` | 날짜 형식이 맞지 않음 | 날짜 형식을 확인 |
| 400 | `INVALID_DATE_RANGE` | `from`이 `to`보다 늦음 | 기간을 고쳐 호출 |
| 400 | `INVALID_CURSOR` | 커서 만료나 조건 불일치 | 처음부터 다시 조회 |
| 400 | `INVALID_PARAMETER` | 정의되지 않은 파라미터 또는 범위를 벗어난 `limit` | 요청을 고쳐 호출 |
| 401 | `INVALID_TOKEN` | 토큰이 없거나 만료됨 | 토큰을 다시 발급받아 재호출 |
| 403 | `INSUFFICIENT_SCOPE` | `orders.read` scope 없음 | 고객성공팀에 권한 요청 |
| 429 | `RATE_LIMITED` | 호출 한도 초과 | `Retry-After`만큼 기다린 뒤 재호출 |
| 500, 503 | `INTERNAL_ERROR`, `SERVICE_UNAVAILABLE` | 서버 오류 | 지수 백오프로 재호출 |

<!-- kicb:ext post -->
## 증분 동기화 구현 방법
고객사 시스템이 신규 주문을 끌어가는 가장 흔한 방식은 마지막 동기화 날짜를 기억해 두었다가 `from`으로 쓰는 것임. 몇 가지를 조심해야 함.
1. 같은 날짜를 여러 번 읽게 되므로 `order_id`로 중복을 거르고, 이미 저장된 주문이면 `updated_at`이 더 새로울 때만 덮어씀.
2. 하루가 끝나는 경계에서 누락이 생기지 않도록 `from`은 마지막으로 성공한 날짜보다 하루 앞에서 시작함.
3. 동기화가 중간에 실패하면 마지막으로 끝까지 읽은 날짜를 갱신하지 않고 같은 날짜부터 다시 읽음.
4. 상태가 바뀌는 주문(출고, 취소)을 놓치지 않으려면 목록의 `updated_at` 비교가 필요하며, 상태 변경만 빠르게 받고 싶다면 웹훅과 병행함.

```python
import time

import requests

BASE = "https://api.daonflow.example"


def fetch_all(token, params):
    headers = {"Authorization": f"Bearer {token}"}
    cursor = None
    while True:
        query = dict(params, **({"cursor": cursor} if cursor else {}))
        res = requests.get(f"{BASE}/v2/orders", params=query, headers=headers, timeout=10)
        if res.status_code == 429:
            time.sleep(float(res.headers.get("Retry-After", "1")))
            continue
        res.raise_for_status()
        body = res.json()
        yield from body["items"]
        cursor = body["next_cursor"]
        if not cursor:
            return
```

## 호환성 원칙
버전은 URL 경로로 구분하며 정책은 API 버전 정책(KIC-DEV-046)을 따름. 같은 버전 안에서는 필드 추가와 오류 코드 추가처럼 기존 클라이언트를 깨뜨리지 않는 변경만 하고, 기존 필드의 의미나 형식을 바꾸는 변경은 새 버전에서만 함. 폐기가 예정된 기능은 이 문서 상단에 표기함. 클라이언트는 `status`에 현재 문서에 없는 값이 나타나도 오류로 처리하지 않고 알 수 없는 상태로 보존하는 방식으로 작성하는 것을 권장함.

## 시험 시나리오
| 시나리오 | 요청 | 기대 결과 |
|---|---|---|
| 조건 없는 첫 페이지 | 파라미터 없이 호출 | 200, 최신 주문부터 정렬된 `items`와 `next_cursor` |
| 마지막 페이지 | `next_cursor`가 `null`이 될 때까지 반복 | 중복 없이 모든 주문을 한 번씩 수신 |
| 상태와 기간 필터 | `status`와 `from`, `to`를 함께 지정 | 조건에 맞는 주문만 반환 |
| 기간 역전 | `from`이 `to`보다 늦음 | 400 `INVALID_DATE_RANGE` |
| 조건이 바뀐 커서 | 다른 `status`로 이전 커서 사용 | 400 `INVALID_CURSOR` |
| scope 없음 | `orders.read`가 없는 클라이언트 | 403 `INSUFFICIENT_SCOPE` |

## 자주 묻는 질문
**전체 주문 건수를 알 수 있는가?**
총 건수는 제공하지 않음. 건수가 필요하면 기간을 나누어 끝까지 읽어 세거나 일일 리포트 API(KIC-DEV-053)를 활용함.

**목록을 읽는 동안 정렬 순서가 바뀔 수 있는가?**
정렬 기준은 생성 시각과 주문 번호로 고정되어 있어 읽는 동안 바뀌지 않음. 바뀔 수 있는 것은 각 주문의 상태 같은 내용뿐임.

**커서를 저장해 두었다가 나중에 이어 읽어도 되는가?**
커서에는 유효 시간이 있어서 오래 저장하는 용도로는 쓸 수 없음. 장기 동기화는 날짜를 기준으로 하고 커서는 한 번의 순회 안에서만 씀.

## 관련 문서
- KIC-DEV-009: 오픈API 인증 가이드
- KIC-DEV-024: 웹훅 이벤트 명세
- KIC-DEV-046: API 버전 정책
- KIC-DEV-049: 주문 생성 API
- KIC-DEV-050: 주문 상태 변경 API
- KIC-DEV-053: 일일 리포트 조회 API
