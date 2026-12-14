<!-- kicb:ext pre -->
## 개요
`POST /v2/inventory/transfer`는 같은 고객사의 서로 다른 두 창고 사이에서 한 품목(SKU)의 재고를 옮기는 API임. 출발 창고에서 수량을 빼고 도착 창고에 같은 수량을 더하는 작업을 하나의 DB 트랜잭션으로 처리하므로, 호출이 성공하면 두 창고의 재고가 함께 바뀌고 실패하면 둘 다 바뀌지 않음. 처리는 동기식이어서 응답을 받은 시점에 이동이 끝나 있으며, 운송 중인 재고를 따로 표현하는 상태는 없음.

주요 사용처는 다음과 같음.
- 공장 창고에서 출하 창고로 재고를 보충하는 정기 이동
- 안전재고 미달 알림(`inventory.low`)을 받은 뒤 여유가 있는 창고에서 부족한 창고로 옮기는 보충
- 창고 통폐합이나 위치 재배치에 따른 일괄 이동(품목마다 한 번씩 호출)

기본 주소는 `https://api.daonflow.example`이며, API 버전은 URL 경로의 `/v2`로 구분함(KIC-DEV-046).

## 호출 흐름
1. 액세스 토큰을 발급받음. 발급 방법은 오픈API 인증 가이드(KIC-DEV-009)를 따름.
2. 재고 조회 API(KIC-DEV-023)로 출발 창고의 `qty_on_hand`와 `qty_reserved`를 확인해 이동 가능 수량을 가늠함.
3. 이 API를 `Idempotency-Key`와 함께 호출함.
4. 응답의 `status`와 이동 후 수량을 확인하고, 필요하면 웹훅으로 두 창고의 재고 변동 이벤트를 받음.

## 권한 범위와 헤더
클라이언트에는 이동 권한을 뜻하는 `inventory.transfer` scope가 필요함. scope는 클라이언트 단위로 발급되며(KIC-DEV-045) 고객성공팀을 통해 요청함. scope가 있어도 클라이언트가 접근할 수 있도록 허용된 창고 사이에서만 이동할 수 있음.

| 헤더 | 필수 | 설명 |
|---|---|---|
| `Authorization` | 예 | `Bearer <access_token>` 형식 |
| `Idempotency-Key` | 예 | 이동 의도 하나를 가리키는 고유 값. UUID를 권장하며 최대 64자 |
| `Content-Type` | 예 | `application/json; charset=utf-8` |
| `X-Request-Id` | 아니오 | 클라이언트가 붙이는 추적용 값. 없으면 서버가 `request_id`를 만들어 응답에 넣음 |

<!-- kicb:ext after="## 요청 본문" -->
### 필드 설명
| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| from_warehouse_id | string | 예 | 출발 창고 식별자. 클라이언트에 허용된 창고여야 하며 비활성 창고(`active`가 `false`, KIC-DEV-051)는 쓸 수 없음 |
| to_warehouse_id | string | 예 | 도착 창고 식별자. 출발 창고와 달라야 하며 비활성 창고는 쓸 수 없음 |
| sku | string | 예 | 이동할 품목 코드. 한 번의 호출에는 품목 하나만 지정함 |
| quantity | integer | 예 | 1 이상의 정수. 한 번에 이동할 수 있는 최대 수량은 1,000,000임 |
| memo | string | 아니오 | 이동 사유 메모, 최대 200자. 이력과 웹훅 데이터에 그대로 남음 |

정의되지 않은 필드가 본문에 있으면 400으로 거절함. 위 예시 본문에는 선택 필드가 생략되어 있음.

### 요청 예시
```bash
curl -X POST "https://api.daonflow.example/v2/inventory/transfer" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: 6f1c2f3e-5b0a-4f6e-9a3d-0c7d3a1b2e45" \
  -H "Content-Type: application/json" \
  -d @transfer.json
```

### 멱등 키 처리 규칙
멱등 키는 호출 한 번이 아니라 이동하려는 의도 하나에 붙임. 네트워크 오류나 응답 유실로 다시 보낼 때는 같은 키를 쓰고, 새로운 이동에는 반드시 새 키를 씀.

| 상황 | 서버 동작 |
|---|---|
| 같은 키, 같은 본문으로 다시 호출 | 처음 응답을 그대로 돌려주고 응답 헤더 `Idempotent-Replayed: true`를 붙임. 재고는 다시 바뀌지 않음 |
| 같은 키, 다른 본문으로 호출 | 409 Conflict, 코드 `IDEMPOTENCY_KEY_REUSED` |
| 같은 키의 첫 요청이 아직 처리 중 | 409 Conflict, 코드 `REQUEST_IN_PROGRESS`와 `Retry-After` 헤더 |

키의 보관 기간은 재고 조정 API(KIC-DEV-008)와 같으며, 기간이 지난 키를 다시 쓰면 새 요청으로 처리되므로 재시도는 그 안에 끝내야 함.

<!-- kicb:ext after="## 제약" -->
### 가용 재고 계산
가용 재고는 `qty_on_hand`에서 `qty_reserved`를 뺀 값이며(KIC-DEV-023), 이동 가능 수량의 기준임. 이동은 출발 창고의 `qty_on_hand`를 줄이고 도착 창고의 `qty_on_hand`를 늘림. 이미 주문에 예약된 수량은 출발 창고에 그대로 남으며 이동 대상이 되지 않음.

### 동시성과 일관성
- 두 창고의 재고 행을 갱신하는 동안 행 잠금을 씀. 잠금은 창고 식별자 오름차순으로 잡으므로 WH-001에서 WH-002로, WH-002에서 WH-001로 가는 이동이 동시에 들어와도 교착이 생기지 않음.
- 운영 DB는 PgBouncer 트랜잭션 풀링 환경이어서(KIC-DEV-020) 세션 단위 잠금이나 세션 변수는 쓰지 않고 트랜잭션 안에서만 잠금을 잡음.
- 잠금을 짧은 시간 안에 얻지 못하면 409 Conflict, 코드 `STOCK_LOCKED`와 `Retry-After` 헤더로 응답함. 같은 키로 다시 호출하면 됨.
- 같은 품목에 대한 이동과 재고 조정(KIC-DEV-008)이 겹치면 먼저 잠금을 얻은 쪽이 먼저 반영되므로, 조정 직후 이동을 호출하는 클라이언트는 조정 응답을 받은 뒤에 호출함.

### 일괄 이동 방법
한 번에 한 품목만 이동할 수 있으므로 여러 품목은 품목마다 새 멱등 키로 호출함. 같은 품목을 여러 창고로 나누어 옮길 때는 순차 호출을 권장하며, 병렬로 호출하면 가용 재고 부족이나 `STOCK_LOCKED`가 불필요하게 늘어남.

<!-- kicb:ext post -->
## 응답
새 이동이 만들어지면 201 Created를, 멱등 키로 재생된 응답이면 200 OK를 돌려줌. 두 경우 본문 구조는 같음.

```json
{
  "transfer_id": "TRF-20260406-0012",
  "status": "COMPLETED",
  "from_warehouse_id": "WH-003",
  "to_warehouse_id": "WH-004",
  "sku": "SKU-70021",
  "quantity": 35,
  "from_qty_on_hand_after": 265,
  "to_qty_on_hand_after": 90,
  "created_at": "2026-04-06T14:03:21+09:00"
}
```

| 필드 | 설명 |
|---|---|
| transfer_id | 이동 한 건의 식별자. 재고 변동 이력과 웹훅 데이터에서 같은 값으로 연결됨 |
| status | 처리 결과. 동기 처리이므로 성공 응답에서는 항상 `COMPLETED`임 |
| from_qty_on_hand_after, to_qty_on_hand_after | 이동 직후 두 창고의 `qty_on_hand` |
| created_at | 서버가 이동을 확정한 시각(ISO 8601, KST 오프셋 포함) |

응답 헤더에는 `X-Request-Id`가 항상 들어가며, 재생된 응답에는 `Idempotent-Replayed: true`가 함께 들어감.

## 오류 응답
오류는 아래 형식으로 돌려주며, `details`는 오류에 따라 있을 수도 없을 수도 있음.

```json
{
  "error": {
    "code": "INSUFFICIENT_STOCK",
    "message": "출발 창고의 가용 재고가 부족함",
    "request_id": "req_01HZXK7M2Q",
    "details": { "available": 12, "requested": 35 }
  }
}
```

| HTTP | 코드 | 상황 | 클라이언트 조치 |
|---|---|---|---|
| 400 | `INVALID_QUANTITY` | 수량이 1 미만이거나 정수가 아니거나 허용 최대치를 넘음 | 요청을 고쳐 새 키로 호출 |
| 400 | `INVALID_REQUEST` | 필수 필드 누락, 정의되지 않은 필드, `Idempotency-Key` 누락 | 요청을 고쳐 호출 |
| 401 | `INVALID_TOKEN` | 토큰이 없거나 만료됨 | 토큰을 다시 발급받고 같은 키로 재호출 |
| 403 | `WAREHOUSE_FORBIDDEN` | scope가 없거나 허용되지 않은 창고를 지정함 | 권한 범위를 고객성공팀에 확인 |
| 404 | `WAREHOUSE_NOT_FOUND` | 존재하지 않는 창고 식별자 | 창고 목록(KIC-DEV-051)으로 식별자 확인 |
| 404 | `SKU_NOT_FOUND` | 존재하지 않는 품목 코드 | 품목 코드 확인 |
| 409 | `IDEMPOTENCY_KEY_REUSED` | 같은 키에 다른 본문 | 새 이동이면 새 키를 발급 |
| 409 | `REQUEST_IN_PROGRESS` | 같은 키의 요청이 처리 중 | `Retry-After`만큼 기다린 뒤 같은 키로 재호출 |
| 409 | `STOCK_LOCKED` | 다른 요청이 같은 재고 행을 잡고 있음 | `Retry-After`만큼 기다린 뒤 같은 키로 재호출 |
| 422 | `INSUFFICIENT_STOCK` | 수량이 출발 창고의 가용 재고보다 큼 | `details.available`을 보고 수량 조정 |
| 422 | `SAME_WAREHOUSE` | 출발과 도착 창고가 같음 | 요청 수정 |
| 422 | `WAREHOUSE_INACTIVE` | 출발 또는 도착 창고가 비활성 상태임 | 창고 상태 확인 |
| 429 | `RATE_LIMITED` | 레이트 리밋 초과(한도는 상단 레이트 리밋 항목 참조) | `Retry-After`만큼 기다린 뒤 같은 키로 재호출 |
| 500, 503 | `INTERNAL_ERROR`, `SERVICE_UNAVAILABLE` | 서버 오류 | 같은 키로 백오프 후 재호출 |

재고가 부족하거나 검증에 실패한 요청은 어떤 재고도 바꾸지 않음.

## 재시도 지침
- 네트워크 오류, 5xx, 429, `Retry-After`가 붙은 409는 같은 `Idempotency-Key`로 다시 호출함. 키를 바꾸면 이동이 두 번 일어날 수 있음.
- 재시도 간격은 지수 방식으로 늘리고 지터를 섞어 여러 클라이언트의 재시도가 한꺼번에 몰리지 않게 함. `Retry-After`가 있으면 그 값 이상 기다림.
- 400번대 응답은 요청 내용이 잘못된 것이므로 재시도하지 않고 요청을 고침. 401은 토큰만 갱신하고 같은 키로 한 번 더 호출함.

```python
import random
import time
import uuid

import requests

BASE = "https://api.daonflow.example"


def transfer(token, payload, max_attempts=5):
    key = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": key}
    for attempt in range(1, max_attempts + 1):
        try:
            res = requests.post(
                f"{BASE}/v2/inventory/transfer", json=payload, headers=headers, timeout=10
            )
        except requests.RequestException:
            res = None
        retry_after = res.headers.get("Retry-After") if res is not None else None
        retryable = (
            res is None
            or res.status_code == 429
            or res.status_code >= 500
            or (res.status_code == 409 and retry_after is not None)
        )
        if not retryable:
            return res
        wait = float(retry_after) if retry_after else min(2 ** attempt, 30)
        time.sleep(wait + random.random())
    raise RuntimeError("재고 이동 호출이 재시도 한도 안에 성공하지 못함")
```

## 후속 이벤트와 이력
이동이 확정되면 출발 창고와 도착 창고에 대해 각각 `inventory.adjusted` 웹훅이 발송됨(KIC-DEV-024). 출발 쪽 `delta`는 음수, 도착 쪽은 양수이며 `reason`은 `TRANSFER`, 두 이벤트의 `data.transfer_id`는 같음. 이동으로 출발 창고가 안전재고 아래로 내려가면 `inventory.low`도 이어서 발송됨.

```json
{
  "event": "inventory.adjusted",
  "id": "evt_01HZY",
  "created_at": "2026-04-06T14:03:21+09:00",
  "data": {
    "warehouse_id": "WH-003",
    "sku": "SKU-70021",
    "delta": -35,
    "reason": "TRANSFER",
    "transfer_id": "TRF-20260406-0012"
  }
}
```

재고 조정 API(KIC-DEV-008)에서도 `reason`에 `TRANSFER`를 쓸 수 있으나, 조정 API는 상대 창고를 기록하지 못해 이력 추적이 끊기므로 창고 간 이동에는 이 API를 사용해야 함. 이동 이력을 조회하는 전용 API는 기술 부채 목록(KIC-DEV-029)의 TD-19로 계획되어 있으며, 그 전까지는 웹 콘솔의 재고 이동 이력 화면에서 확인함.

## 이동 직후 재고 확인
이동 직후 재고 조회 API(KIC-DEV-023)를 호출하면 응답 캐시 때문에 이동 전 수량이 잠시 보일 수 있음. 정확한 수량이 필요하면 이 API 응답의 `from_qty_on_hand_after`와 `to_qty_on_hand_after`를 기준으로 삼고, 조회 API 값은 캐시가 갱신된 뒤 대조함. 고객 지원에서 재고 불일치 문의를 받아 창고 간 이동이 한쪽만 반영되었는지 의심하게 되면(KIC-CUS-043의 점검 항목) 이 API의 `transfer_id`로 두 창고의 변동 이력이 짝을 이루는지 확인함.

## 시험 시나리오
| 시나리오 | 요청 | 기대 결과 |
|---|---|---|
| 정상 이동 | 가용 재고 이내 수량, 새 키 | 201, 두 창고 수량 갱신, 웹훅 2건 |
| 응답 유실 후 재시도 | 같은 키, 같은 본문 | 200과 `Idempotent-Replayed: true`, 재고는 한 번만 이동 |
| 키 재사용 | 같은 키, 다른 수량 | 409 `IDEMPOTENCY_KEY_REUSED`, 재고 변화 없음 |
| 가용 재고 초과 | 수량이 가용 재고보다 큼 | 422 `INSUFFICIENT_STOCK`, 재고 변화 없음 |
| 예약 수량 포함 | `qty_on_hand` 이내지만 가용 재고 초과 | 422 `INSUFFICIENT_STOCK` |
| 교차 이동 동시 호출 | A에서 B로, B에서 A로 동시에 호출 | 모두 성공하거나 한쪽이 `STOCK_LOCKED` 뒤 재시도로 성공, 교착 없음 |
| 같은 창고 지정 | 출발과 도착이 동일 | 422 `SAME_WAREHOUSE` |

## 성능과 감사
응답 시간과 오류율 목표는 order-api 부하 테스트에서 쓴 기준(p95 500ms 이하, 오류율 0.1% 이하, KIC-DEV-016)을 같게 적용함. 모든 호출에는 클라이언트 식별자(`client_id`), 멱등 키, `request_id`가 감사 로그로 남으며, 이동이 확정된 건은 `transfer_id`로 재고 변동 이력과 연결됨.

## 자주 묻는 질문
**여러 품목을 한 번에 옮길 수 있는가?**
한 번에 하나의 품목만 지정할 수 있음. 여러 품목은 품목마다 새 멱등 키로 순차 호출함.

**이동 중 상태나 도착 확인 단계가 있는가?**
없음. 응답이 성공이면 이동이 끝난 것이며, 실물이 아직 이동 중이라면 이동 처리 시점을 실물 도착 시각에 맞추는 것은 호출하는 쪽의 몫임.

**예약된 수량도 옮길 수 있는가?**
옮길 수 없음. 이동 가능 수량은 가용 재고, 즉 현재고에서 예약 수량을 뺀 값임.

**잘못 이동한 경우 되돌리려면?**
삭제 API는 없음. 도착 창고에서 출발 창고로 반대 방향 이동을 새 키로 호출해 바로잡으며, 두 이동은 이력에 모두 남음.

## 관련 문서
- KIC-DEV-008: 재고 조정 API (reason 값과 멱등 키 보관 기간)
- KIC-DEV-009: 오픈API 인증 가이드
- KIC-DEV-023: 재고 조회 API (가용 재고 계산과 응답 캐시)
- KIC-DEV-024: 웹훅 이벤트 명세
- KIC-DEV-046: API 버전 정책
- KIC-DEV-051: 창고 목록 조회 API (창고 식별자와 사용 여부)
