<!-- kicb:ext pre -->
## 이 가이드의 대상과 범위
이 가이드는 고객사 서버가 다온플로우 오픈API를 호출하기 위해 액세스 토큰을 받아 쓰는 방법을 설명함. 읽는 사람은 고객사의 연동 개발자이며, 서버끼리 주고받는 호출만 다룸. 모바일 앱이나 웹 콘솔에서 사용자가 로그인할 때 쓰는 토큰은 사용자 로그인 흐름에 속하며 이 가이드의 범위가 아님. 선택 배경은 오픈API 인증 방식 ADR(KIC-DEV-045)에 있음.

## 시작 전에 준비할 것
1. 연동에 필요한 API 목록을 정리해 고객성공팀에 자격 증명 발급을 요청함. 요청에는 호출할 API와 접근해야 하는 창고 범위를 함께 적어야 클라이언트에 알맞은 scope를 부여할 수 있음.
2. 발급 후 받는 것은 `client_id`와 `client_secret` 한 쌍이며, 두 값으로 허용된 scope 안에서만 토큰이 발급됨.
3. `client_secret`은 처음 표시된 화면을 닫으면 다시 볼 수 없으므로 그 자리에서 시크릿 저장소에 옮겨 둠.
4. 시크릿은 고객사 서버에서만 보관함. 브라우저 스크립트, 모바일 앱, 공개 저장소에 들어가면 안 됨.

| 용어 | 설명 |
|---|---|
| client_id | 클라이언트를 구분하는 공개 식별자 |
| client_secret | 클라이언트임을 증명하는 비밀 값. 유출되면 누구나 같은 권한으로 호출할 수 있음 |
| scope | 클라이언트가 호출할 수 있는 API 범위. 예: `orders.read`, `inventory.adjust` |
| 액세스 토큰 | API 호출마다 `Authorization` 헤더에 싣는 짧은 수명의 증표 |

<!-- kicb:ext after="## 흐름" -->
### 토큰 요청 상세
토큰 요청은 폼 형식 본문으로 보냄. 자격 증명은 본문에 넣거나 HTTP Basic 인증 헤더로 보낼 수 있고 둘 중 하나만 쓰면 됨.

```bash
curl -X POST "https://api.daonflow.example/oauth/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "grant_type=client_credentials" \
  -d "client_id=$CLIENT_ID" \
  -d "client_secret=$CLIENT_SECRET" \
  -d "scope=orders.read inventory.adjust"
```

`scope`를 생략하면 클라이언트에 허용된 모든 scope로 토큰이 발급됨. 필요한 범위만 요청하는 편이 유출 시 피해를 줄이므로 권장함.

성공 응답의 모양은 아래와 같음. `expires_in`은 서버 정책이 정한 초 단위 값이며 문서에 적힌 숫자에 기대지 말고 응답 값을 그대로 써야 함.

```text
{
  "access_token": "<불투명 문자열>",
  "token_type": "Bearer",
  "expires_in": <서버가 알려 주는 초 단위 값>,
  "scope": "orders.read inventory.adjust"
}
```

| 응답 필드 | 설명 |
|---|---|
| access_token | API 호출에 쓰는 토큰. 구조를 해석하거나 파싱하지 않음 |
| token_type | 항상 `Bearer` |
| expires_in | 토큰이 유효한 남은 시간(초) |
| scope | 실제로 부여된 scope. 요청한 것보다 적을 수 있음 |

### 토큰 사용
발급받은 토큰은 모든 API 요청의 `Authorization: Bearer <access_token>` 헤더에 실음. 하나의 토큰은 만료 전까지 여러 요청에서 재사용할 수 있으므로, 호출할 때마다 새로 받지 않고 프로세스 안에 보관해 두고 씀. 토큰 발급 엔드포인트에도 호출 한도가 있어 요청마다 새 토큰을 받는 구현은 한도에 걸리기 쉬움.

### 갱신 시점 계산
흐름의 3단계가 정한 여유 시간을 만료 시각에서 뺀 시점에 새 토큰을 받음. 만료 시각을 계산할 때는 서버 시계가 아니라 토큰을 받은 순간부터 재는 로컬의 단조 증가 시계를 쓰는 편이 서버와 고객사 서버 사이의 시각 차이에 흔들리지 않음.

```python
import threading
import time

import requests

TOKEN_URL = "https://api.daonflow.example/oauth/token"


class TokenManager:
    def __init__(self, client_id, client_secret, scope, margin_sec):
        self._cred = {"grant_type": "client_credentials", "client_id": client_id,
                      "client_secret": client_secret, "scope": scope}
        self._margin = margin_sec  # 흐름 3단계에서 정한 여유 시간
        self._lock = threading.Lock()
        self._token = None
        self._refresh_at = 0.0

    def get(self):
        if self._token is None or time.monotonic() >= self._refresh_at:
            with self._lock:
                if self._token is None or time.monotonic() >= self._refresh_at:
                    self._fetch()
        return self._token

    def _fetch(self):
        res = requests.post(TOKEN_URL, data=self._cred, timeout=10)
        res.raise_for_status()
        body = res.json()
        self._token = body["access_token"]
        self._refresh_at = time.monotonic() + body["expires_in"] - self._margin
```

### 여러 인스턴스에서 토큰 공유
서버가 여러 대이면 인스턴스마다 토큰을 따로 받아도 되지만, 만료 시점에 모든 인스턴스가 동시에 발급을 요청하면 한꺼번에 몰림. 갱신 시점에 인스턴스별로 작은 무작위 편차를 더해 몰림을 분산하고, 같은 프로세스 안에서는 위 예제처럼 잠금으로 한 스레드만 발급을 요청하게 함. 공유 저장소에 토큰을 두고 쓸 때는 그 저장소의 접근 권한이 시크릿과 같은 수준이어야 함.

<!-- kicb:ext post -->
## 오류 응답과 원인
토큰 엔드포인트의 오류는 아래 형식으로 내려옴.

```json
{ "error": "invalid_client", "error_description": "client authentication failed" }
```

| HTTP | error | 의미 | 조치 |
|---|---|---|---|
| 400 | `invalid_request` | 필수 파라미터 누락, 형식 오류 | 요청 본문을 확인 |
| 400 | `unsupported_grant_type` | `grant_type`이 `client_credentials`가 아님 | 값을 고침 |
| 400 | `invalid_scope` | 허용되지 않은 scope 요청 | 허용 범위를 확인하고 고객성공팀에 추가 요청 |
| 401 | `invalid_client` | 자격 증명 불일치, 폐기된 클라이언트 | 재시도 규칙을 적용한 뒤에도 실패하면 자격 증명을 점검 |
| 429 | `rate_limited` | 발급 호출 한도 초과 | `Retry-After`만큼 기다림 |
| 503 | `server_error` | 일시적 서버 오류 | 지수 백오프로 재시도 |

401은 자격 증명이 틀렸을 때 가장 흔하지만 키를 막 교체한 직후의 전파 지연으로도 생길 수 있어서 위 재시도 규칙을 먼저 적용함. 그래도 같은 응답이 계속되면 시크릿을 새로 복사했는지, 앞뒤 공백이 붙지 않았는지, 환경 변수가 다른 값으로 덮어써지지 않았는지 순서대로 확인함.

API 호출 쪽의 `INVALID_TOKEN` 응답은 토큰이 만료되었거나 잘못된 경우이므로 토큰을 새로 받아 같은 요청을 한 번만 다시 보냄. 새 토큰으로도 같은 오류가 나면 자격 증명 문제로 보고 재시도를 멈춤.

## 시크릿 관리와 교체
- 시크릿은 코드와 설정 파일에 넣지 않고 시크릿 저장소에서 실행 시점에 읽어 옴.
- 로그에는 요청 본문 전체를 남기지 않음. 요청 디버깅 중에도 `client_secret`과 `access_token`은 마스킹함.
- 담당자가 바뀌거나 유출이 의심되면 고객성공팀에 재발급을 요청함. 재발급 때는 이전 시크릿을 바로 폐기할지 일정 기간 겹쳐 둘지를 요청 시점에 함께 정함.
- 교체 순서는 새 시크릿을 먼저 서버에 반영하고 정상 발급을 확인한 뒤에 이전 시크릿을 폐기하는 것임. 순서가 반대이면 그 사이에 모든 호출이 401을 받음.

## 구현 점검표
| 점검 항목 | 확인 방법 |
|---|---|
| 시크릿이 서버 밖으로 나가지 않는가 | 앱 번들과 프런트엔드 코드에 값이 없는지 검색 |
| 토큰을 재사용하는가 | 호출 로그에서 토큰 발급 호출이 API 호출보다 훨씬 드문지 확인 |
| 갱신이 동시에 몰리지 않는가 | 만료 시점 전후의 발급 요청 분포 확인 |
| 401 재시도가 무한히 돌지 않는가 | 실패 시나리오를 만들어 재시도 횟수 확인 |
| scope가 최소한인가 | 사용하지 않는 scope를 요청에서 제거 |
| 서버 시각이 맞는가 | NTP 동기화 상태 확인 |

## 문제 해결
| 증상 | 가능한 원인 | 조치 |
|---|---|---|
| 토큰은 받았는데 모든 API가 403 | 요청한 scope가 호출하는 API에 맞지 않음 | 응답의 `scope` 값을 확인하고 필요한 scope를 추가로 요청 |
| 갑자기 모든 호출이 401 | 토큰 만료 후 갱신이 멈춤 또는 시크릿 폐기 | 갱신 로직의 오류 로그 확인, 시크릿 상태를 고객성공팀에 문의 |
| 특정 시간대에만 토큰 발급이 느림 | 여러 인스턴스가 같은 시각에 갱신 | 갱신 시점에 무작위 편차 추가 |
| 개발 중에는 되는데 운영 배포 뒤에만 실패 | 고객사가 개발용과 운영용 자격 증명을 따로 쓰는데 운영용에 scope나 창고 권한이 빠져 있음 | 운영용 클라이언트의 권한 범위를 고객성공팀에 확인 |

## 자주 묻는 질문
**토큰을 여러 개 동시에 받아도 되는가?**
같은 클라이언트로 여러 토큰이 동시에 유효할 수 있고, 새로 발급해도 이전 토큰이 즉시 무효가 되지는 않음. 다만 불필요한 발급은 호출 한도를 소모하므로 필요한 만큼만 받음.

**리프레시 토큰은 왜 주지 않는가?**
이 방식에서는 시크릿으로 언제든 새 액세스 토큰을 받을 수 있어서 리프레시 토큰이 필요 없음. 토큰 회전 같은 정책은 사용자 로그인 흐름에만 적용됨(KIC-DEV-003).

**scope를 나중에 추가하려면?**
고객성공팀에 요청함. 추가 후에는 새로 발급받는 토큰부터 반영되므로, 이미 쥐고 있는 토큰은 만료까지 이전 scope로 동작함.

**시크릿을 잃어버렸다면?**
복구할 수 없으며 재발급만 가능함. 재발급 요청과 함께 이전 시크릿을 폐기하는 시점도 정함.

## 관련 문서
- KIC-DEV-003: 인증 토큰 만료 정책 ADR
- KIC-DEV-007: 주문 목록 조회 API
- KIC-DEV-008: 재고 조정 API
- KIC-DEV-045: 오픈API 인증 방식 ADR
