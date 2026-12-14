# 에이전트와 문서 시스템 연결하기

기존 에이전트, 모델, 문서 시스템을 그대로 쓰세요. K-IC Benchmark의 러너가 파동 문서와 질문을 에이전트에 보내고, 기록을 저장하고, 채점하고, 제출 패키지를 만듭니다. 구현할 것은 에이전트와 문서 시스템을 잇는 메서드뿐이며 데이터 순회, 질문 제시, 채점, 제출 JSON 조립은 하지 않습니다. 평가 규칙은 [실행 규약](RUN_PROTOCOL.md)에 있습니다.

러너는 모델을 직접 호출하지 않습니다. 모델과 문서 시스템 호출은 모두 어댑터가 하고, 유료 단계는 `--confirm-paid-calls`를 줘야 시작합니다.

## 1. 시작 파일 만들기

저장소 루트에서 실행합니다(Python 3.11 이상, 설치할 패키지 없음).

```bash
python3 -m harness.runner init
```

`my_harness.py`([템플릿](../examples/harness_template.py))와 `run.json`이 만들어집니다. 모델을 호출하지 않고 기존 파일을 덮어쓰지 않습니다. `run.json`은 키가 정확히 네 개입니다.

| 키 | 내용 |
|---|---|
| `release` | 이 저장소 루트 경로(`release/` 디렉터리가 있는 곳). 설정 파일 기준 상대 경로 |
| `output` | 실행 기록과 `submission.zip`을 둘 디렉터리 |
| `adapter` | `모듈:클래스` 경로. 기본은 `my_harness:BenchmarkHarness` |
| `options` | 어댑터 생성자에 넘길 객체 |

`my_harness.py`의 TODO 메서드를 구현합니다. 자격 증명은 환경 변수에 두고 파일이나 제출물에 넣지 않습니다. 생성자와 `identity()`는 네트워크 호출 없이 로컬에서만 동작해야 합니다.

| 메서드 | 구현할 것 |
|---|---|
| `identity()` | 시스템·모델·하네스 버전과 설정을 JSON으로. 자격 증명 제외 |
| `run_interaction(request)` | 새 대화 하나를 실행하고 설정과 전체 메시지 기록을 돌려줌 |
| `freeze(label)` | 한 파동의 쓰기가 모두 끝나기를 기다린 뒤 상태를 식별하는 JSON을 돌려줌 |
| `verify_checkpoint(label, checkpoint)` | 시스템이 체크포인트와 다르면 예외 |
| `restore(label, checkpoint)` | A 과업 전에 시스템을 체크포인트 상태로 되돌림 |
| `snapshot()` | 시스템에서 직접 읽은 문서 200개의 상태를 돌려줌. 읽을 수 없으면 `NotImplementedError` |
| `total_cost_usd(phase)` | `"ingestion"` 또는 `"tests"` 단계의 총 비용(USD) |

## 2. 에이전트 연결

`run_interaction`은 `request.message`를 한 글자도 바꾸지 않고 새 대화의 유일한 사용자 메시지로 보냅니다. `request.phase`가 무엇을 할지 정합니다.

| phase | 메시지 | 에이전트가 하는 일 | 호출 수 |
|---|---|---|---:|
| `ingestion` | 저장 지시와 문서 본문(`wave`, `doc_id`, `rev` 제공) | 문서 시스템에 문서를 저장하거나 갱신 | 400 |
| `questions` | 질문 문장과 답변 형식 한 줄 | 문서 시스템을 검색·읽어서 답함 | 444 |
| `tasks` | 과업 문장 | 문서 시스템에서 문서를 고치거나 만듦 | 56 |

정답, 근거, 채점 기준은 에이전트에 주지 않습니다. 러너는 주지 않으므로, 에이전트의 도구가 저장소 디렉터리나 `release/`에 닿지 않게 하세요. 시스템의 도구(MCP 등)는 어댑터가 에이전트에 연결합니다.

### 기록 형식

`InteractionRecord(settings, messages)`를 돌려줍니다. 모양을 보이는 예입니다.

```python
from harness.adapter import InteractionRecord

record = InteractionRecord(
    settings={"model": "your-model-id"},
    messages=[
        {"role": "user", "content": request.message},
        {"role": "assistant", "content": "기록된 응답", "usage": {"input_tokens": 10, "output_tokens": 3}},
    ],
)
```

- 시스템 프롬프트, 가져온 문맥, 어시스턴트 응답, 도구 호출과 결과를 에이전트가 실제로 본 그대로 담습니다.
- 모든 어시스턴트 응답에 API가 보고한 `usage`(`input_tokens`, `output_tokens`)가 있어야 합니다. 추정하거나 세션 합계를 나누지 마세요.
- `settings`에는 `model`이 있어야 하고 한 단계(주입, 질문과 과업) 안에서 모든 호출이 같아야 합니다. 설정을 바꾸려면 새 `output` 디렉터리를 쓰세요.
- 사용자 메시지는 `request.message` 하나뿐이어야 합니다. 다르면 러너가 거부합니다.
- 질문과 과업은 마지막 어시스턴트 텍스트가 최종 답변으로 채점됩니다.
- 기록할 수 없는 내부 모델 호출이 있으면 공개하세요.

## 3. 문서 시스템 상태 보존

- **파동.** 러너는 파동 1~5를 순서대로 보냅니다. 파동마다 모든 쓰기가 끝나면 `freeze("wave-N")`을 부르고, 반환 뒤 시각을 파동 기록에 남깁니다. 시스템의 비동기 쓰기와 색인이 끝날 때까지 기다리고 돌려주세요. 에이전트 턴이 끝났다고 쓰기가 끝난 것은 아닙니다.
- **질문 중에는 문서를 바꾸지 않습니다.** 질문 444개에서는 쓰기 도구를 막는 것이 안전합니다. 프롬프트로 쓰지 말라고 하는 것으로는 부족합니다. 러너는 질문이 끝난 뒤 `verify_checkpoint("wave-5", …)`로 문서가 그대로인지 확인합니다.
- **A 과업.** 과업마다 `restore`로 파동 5 상태로 되돌린 뒤 실행하고, 끝나면 `snapshot()`으로 시스템을 읽어 전 스냅샷(주입 직후에 한 번 읽어 둔 것)과 비교해 채점합니다. `snapshot()`은 코퍼스 문서 200개 모두의 `DocState(문서ID, 제목, 최신 본문, 개정 본문 목록)`를 담은 `Snapshot.core`와, 코퍼스 밖에서 새로 생긴 문서의 `Snapshot.extra`를 돌려줍니다. 개정 이력을 읽을 수 없으면 `revs=None`으로 두며, 개정 수를 보는 검사는 실패합니다. 시스템을 읽을 수 없으면 `NotImplementedError`를 던지세요. A 과업은 미지원(실패)으로 기록되고 질문은 그대로 돕니다.
- **재개.** 같은 `output`에서 다시 실행하면 끝난 호출은 반복하지 않고 `freeze`된 가장 마지막 체크포인트만 `verify_checkpoint`로 확인합니다. 호출이 에이전트에 닿았는지 불확실하면 `.inflight` 표시가 남고, 러너가 재개를 거부합니다. 증거를 확인하고 정리한 뒤 다시 실행하세요. 마커를 지우는 것만으로는 안전한 재실행이 아닙니다. 어댑터가 돌려준 원본은 검증 전에 `.returned`로 저장되어 검증 실패가 유료 재호출로 이어지지 않습니다.

### 비용

`total_cost_usd(phase)`는 주입이 끝난 뒤와 평가가 끝난 뒤 한 번씩 불립니다. 에이전트 호출, 문서 시스템 처리, 재시도, 이 실행에 속한 백그라운드 작업을 한 번씩만 세고, 채점과 인프라는 뺍니다. 실행기를 다시 돌리지 않고 저장된 사용량 기록에서 계산하세요. 비용이 실제로 없을 때만 0을 돌려줍니다.

## 4. 연결 확인

```bash
python3 -m harness.runner prepare
```

릴리스 해시를 검증하고, 어댑터를 불러 `identity()`를 `<output>/run.json`에 저장합니다. 에이전트를 호출하지 않으며 연결이 맞는지는 증명하지 않습니다. 유료 실행 전에 목 응답으로 도구 연결, 응답 기록, 쓰기 격리를 확인하세요.

러너와 패키징은 모델 없이 오프라인 예제로 끝까지 돌려 볼 수 있습니다.

```bash
python3 -m harness.runner init
# run.json의 adapter를 "examples.offline_adapter:OfflineAdapter"로 바꾸고
python3 -m harness.runner prepare
python3 -m harness.runner ingest --confirm-paid-calls
python3 -m harness.runner evaluate --confirm-paid-calls
python3 -m harness.runner package
```

[오프라인 예제](../examples/offline_adapter.py)는 문서를 파일에 저장하고 모든 질문에 "문서에 없다"고 답합니다. 점수에는 의미가 없고, 파이프라인이 도는지만 보여 줍니다.

## 5. 실행과 제출

```bash
python3 -m harness.runner ingest --confirm-paid-calls    # 파동 1~5, 쓰기 400회
python3 -m harness.runner evaluate --confirm-paid-calls  # 질문 444, A 과업 56
python3 -m harness.runner package                        # <output>/submission.zip
```

유료 모델과 시스템 호출 비용을 승인한 뒤에만 `ingest`와 `evaluate`를 실행하세요. 둘 다 `--config FILE`로 다른 설정 파일을 쓸 수 있습니다.

`submission.zip`에는 정확히 두 파일이 들어갑니다.

| 파일 | 내용 |
|---|---|
| `ingestion.json` | 릴리스 이름과 `dataset_sha256`, 설정, 파동 기록, 주입 총 비용, 쓰기 400개의 전체 대화 기록 |
| `tests.json` | 설정, 총 비용, 범주별 점수 요약, 질문·과업 500개 각각의 대화 기록과 판정(`pass`·`fail`·`undetermined`), A 과업의 문서 변경 내역 |

`package`는 저장된 증거만 읽고 모델을 호출하지 않으며, 만든 뒤 릴리스와 대조해 다시 검증하고, 기존 ZIP을 덮어쓰지 않습니다. 결과 공유 방법은 [실행 규약](RUN_PROTOCOL.md#6-결과-보고)을 보세요.

모델, 시스템, 코드, 설정을 바꿀 때는 새 `output` 디렉터리를 쓰세요. 같은 디렉터리에서 입력이 바뀌면 러너가 거부합니다.

## 6. 예: MCP 도구만 가진 에이전트 (omp)

[`examples/omp_adapter.py`](../examples/omp_adapter.py)는 대화마다 헤드리스 `omp`를 새로 띄워 한 MCP 서버의 도구만 주는 어댑터입니다. 응답별 `usage`와 비용이 `--mode json` 출력에서 그대로 들어와서 기록 형식을 채울 수 있습니다.

- 내장 도구(bash, read, write, 웹 검색)는 `--tools`에 MCP 도구 이름만 넣어 끕니다. 질문(`questions`)에는 `read_tools`만, 주입과 과업에는 `write_tools`도 줍니다.
- 시스템마다 바뀌는 것은 `server`(`--only-mcp`), 도구 이름 두 목록, `location`(전용 폴더·페이지·슬러그 접두사를 설명하는 문장)뿐입니다. 모델, 사고 수준, 시스템 프롬프트 틀, 비용·시간 상한은 모든 시스템에 같게 둡니다.
- 에이전트가 파일을 보지 못하도록 빈 디렉터리에서 실행하고, `omp`의 대화 압축을 꺼서 기록이 덧붙이기만 하게 합니다.
- `freeze`, `verify_checkpoint`, `restore`, `snapshot`은 시스템을 어떻게 읽을 수 있는지에 달려 있습니다. 기본 구현은 기다리기만 하고 `snapshot`·`restore`는 `NotImplementedError`입니다. 읽을 수 있는 시스템이면 클래스를 상속해 `checkpoint_identity`, `restore`, `snapshot`을 구현하세요.

전체 실행 전에 비용과 지연을 보려면 작은 릴리스를 만들어 `run.json`의 `release`에 지정합니다.

```bash
python3 -m kicb mini --docs 12 --per-cat 8 --out tmp/mini   # 문서 12개, 질문 약 34개, 자체 dataset_sha256
```

작은 릴리스의 점수는 전체 릴리스와 비교할 수 없습니다. 연결과 비용·지연을 확인하는 용도입니다.
