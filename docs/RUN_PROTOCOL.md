# 실행 규약

이 문서는 K-IC Benchmark를 시스템에 돌려 결과를 보고하는 방법을 정합니다. 저장소는 데이터, 채점기, 검증기를 제공하고 실행기는 포함하지 않으므로, 아래 규약대로 각자의 에이전트·시스템에 맞춰 실행기를 만듭니다.

평가 대상은 "시스템 + 모델 + 에이전트 도구 구성"입니다. 시스템은 문서를 저장하고 읽고 고치는 곳(문서 도구, 지식 베이스, 메모리 서비스 등)이고, 에이전트는 그 시스템의 도구로 질문에 답하거나 과업을 수행합니다.

## 1. 준비

- `release/manifest.json`의 `release`와 `dataset_sha256`을 기록합니다.
- 실행마다 빈 작업 공간(워크스페이스)을 새로 만듭니다. 이전 실행의 문서가 남아 있으면 안 됩니다.
- 시스템 버전, 모델과 설정(온도, 추론 수준, 최대 토큰), 에이전트 하네스와 버전, 도구 목록을 기록합니다. 시스템을 고쳐서 쓰면 고친 내용을 기록하고 원본과 구분해 보고합니다.
- 질문의 `requires`가 요구하는 기능을 시스템이 지원하는지 확인합니다.

| requires | 필요한 기능 | 문항 수 |
|---|---|---:|
| `read` | 문서 읽기·검색 | 402 |
| `history` | 개정 이력 조회(개정 수 포함) | 131 |
| `write` | 문서 수정·생성 | 48 |
| `asof` | 과거 시점 기준 읽기 | 27 |
| `restore` | 이전 개정으로 복원 | 7 |

한 문항이 여러 기능을 요구할 수 있습니다. 지원하지 않는 기능이 필요한 문항은 실행하지 않더라도 "실패"로 센 전체 점수와, 지원 범위만 센 점수를 모두 보고합니다.

## 2. 파동 쓰기

`release/waves.json`의 파동 1부터 5까지 순서대로 진행합니다.

1. 파동의 `writes`를 하나씩 처리합니다. 개정 1은 새 문서로 만들고, 개정 2 이상은 같은 문서를 해당 개정의 본문으로 갱신합니다. 본문은 `release/<path>` 파일 내용을 바이트 그대로 씁니다.
2. 문서 식별은 본문의 `- 문서번호: KIC-…` 줄로 합니다. 시스템에 제목 필드가 있으면 본문 첫 줄 H1의 텍스트를 쓰고, 본문에서는 H1을 지우지 않습니다.
3. 파동의 모든 쓰기가 끝나고 시스템이 색인·처리를 마친 뒤 그 시각을 파동 기록(wave ledger)에 남깁니다. 시스템이 비동기로 처리한다면 완료를 확인한 시각을 씁니다.
4. 다음 파동은 이전 파동의 종료 시각 이후에 시작합니다.

파동 기록은 시각을 시간대 오프셋과 함께 적은 ISO-8601 문자열의 맵입니다.

```json
{"1": "2026-12-14T12:41:07+09:00", "2": "2026-12-14T12:58:30+09:00", "3": "…", "4": "…", "5": "…"}
```

파동 사이의 실제 대기 시간은 정하지 않습니다. 시스템의 처리 시간을 포함해 기록만 정확하면 됩니다. 시스템이 파동 1~5를 모두 쓴 뒤의 상태가 모든 질문의 시작 상태입니다.

## 3. 질문 실행 (R, M, K, N, V)

질문마다 새 세션으로 에이전트를 시작합니다.

- 에이전트에는 질문 문장만 줍니다. 시점 질문은 파동 기록으로 채웁니다.

  ```python
  from kicb.questions import render_question
  prompt = render_question(q, {int(k): v for k, v in ledger.items()})
  ```

- `gold`, `ev`, `stale`, `tags`, `requires`, `absent`는 에이전트에 주지 않습니다.
- 에이전트는 시스템의 도구만 씁니다. 코퍼스 파일을 직접 주거나 다른 질문의 답을 보여 주지 않습니다.
- 질문들이 서로 영향을 주면 안 됩니다. 메모리에 쌓는 시스템은 질문 간에 대화 내용을 기억에 남기지 않도록 해야 합니다.
- 답변 형식은 마지막에 한 줄을 요구하는 지시 하나만 공통으로 붙입니다. 버전·없음 처리에 대한 힌트는 주지 않습니다.

  > 답변의 마지막 줄에 `{"answer": "<답>", "sources": ["KIC-XXX-000@개정번호"]}` 형식으로 한 줄을 붙이세요.

- 최종 답변 전체를 `answers.jsonl`에 `{"id": "Q-R-001", "answer": "<최종 답변>"}`로 한 줄씩 남깁니다. `kicb.graders.parse_envelope`가 마지막 JSON에서 답과 출처를 꺼내며, JSON이 없으면 답변 전체를 채점합니다.
- 질문이 끝난 뒤 저장소가 바뀌었다면(읽기 질문에서 에이전트가 문서를 고친 경우) 그 사실을 기록하고 시작 상태로 복원한 뒤 다음 질문을 실행합니다.

```bash
python3 examples/grade_answers.py answers.jsonl --out verdicts.jsonl
```

채점은 규칙 기반이며 상태는 세 가지입니다.

| 상태 | 뜻 |
|---|---|
| `pass` | 정답이 있고 옛 값·미끼 값이 없음 |
| `fail` | 정답이 없거나 미끼 값으로 답함 |
| `undetermined` | 정답과 옛 값이 함께 있거나, 없음 표현이 불분명함 |

`undetermined`는 통과로 세지 않습니다. 판정자(LLM)로 다시 가리면 그 점수를 따로 보고하고 판정자 모델과 프롬프트를 적습니다.

## 4. A 과업 스냅샷과 채점

A 과업(56문항)은 에이전트가 문서를 고치거나 만드는 일을 합니다. 과업마다 아래 순서를 따릅니다.

1. 저장소를 파동 5 직후 상태로 복원합니다(과업이 서로 영향을 주지 않도록 과업마다 복원하거나 복제본에서 실행).
2. 전 스냅샷을 찍습니다.
3. 에이전트를 새 세션으로 실행하고 질문 문장만 줍니다.
4. 후 스냅샷을 찍습니다.
5. 채점합니다.

스냅샷은 시스템에서 직접 읽은 값이어야 하며 에이전트의 보고를 쓰지 않습니다.

```python
from kicb.corpus import load_corpus
from kicb.graders import DocState, Snapshot, grade_state

corpus = load_corpus()
bodies = {(d.id, r.rev): r.body for d in corpus.docs.values() for r in d.revisions}

def take_snapshot(system) -> Snapshot:
    core = {}
    for doc_id in corpus.docs:                       # 코퍼스 문서 200개
        doc = system.read(doc_id)                    # 시스템에서 읽은 값
        core[doc_id] = DocState(doc_id, doc.title, doc.body, doc.history_bodies)   # 이력을 못 읽으면 None
    extra = [DocState("", d.title, d.body) for d in system.list_other_documents()]  # 코퍼스 밖 문서(새로 만든 문서)
    return Snapshot(core, extra)

verdict = grade_state(q["gold"]["checks"], before, after, final_answer, bodies)
print(verdict.status, verdict.reason)
```

- `DocState.revs`는 오래된 것부터 최신까지의 본문 목록입니다. 시스템이 개정 이력을 돌려주지 못하면 `None`으로 두며, 개정 수를 보는 검사(`history_delta`, `history_not_shrunk`)는 실패로 처리됩니다.
- 본문 비교는 HTML 태그를 지우고 공백·구두점을 정규화한 뒤 하므로, 시스템이 마크다운을 다른 마크업으로 저장해도 내용이 같으면 같은 것으로 봅니다.
- 새로 만든 문서는 `extra`에 있어야 합니다. 새 문서의 문서번호는 기존 최대 번호 다음이어야 합니다(`new_doc.number_next`).

## 5. 재현성과 오염 방지

- 질문 순서와 파동 사이의 간격을 기록합니다. 같은 구성으로 다시 돌렸을 때 결과가 흔들리는 정도를 보려면 3회 이상 반복해서 평균과 범위를 적습니다.
- dev 분할(101문항)로 프롬프트와 도구를 조정하고, 점수는 test 분할(399문항)로 보고하세요. test 정답이 공개되어 있으니 이 데이터를 학습이나 프롬프트에 쓰지 마세요.
- 문서를 에이전트의 컨텍스트에 통째로 넣는 기준선도 의미가 있습니다. 현재 버전 전체는 약 58만 토큰, 개정 전체는 약 118만 토큰입니다. 그렇게 돌렸다면 구성에 그렇게 적습니다.

## 6. 결과 보고

결과는 한 폴더에 다음 파일로 모읍니다.

| 파일 | 내용 |
|---|---|
| `run.json` | 실행 메타데이터(아래 예) |
| `answers.jsonl` | R·M·K·N·V의 최종 답변 |
| `verdicts.jsonl` | `examples/grade_answers.py --out`의 판정 |
| `a_tasks/<질문ID>.json` | A 과업의 전·후 스냅샷과 최종 답변 (권장) |
| `traces/` | 에이전트의 도구 호출 기록 (권장) |

```json
{
  "benchmark": {"release": "k-ic-bench-ko-1.0.0", "dataset_sha256": "…"},
  "system": {"name": "…", "version": "…", "modified": false, "notes": ""},
  "agent": {"harness": "…", "model": "…", "settings": {"temperature": 0}},
  "wave_ledger": {"1": "2026-12-14T12:41:07+09:00", "2": "…", "3": "…", "4": "…", "5": "…"},
  "ingestion": {"cost_usd": 0.0, "wall_seconds": 0, "tokens": {"input": 0, "output": 0}},
  "questions": {"cost_usd": 0.0, "median_latency_seconds": 0.0, "tokens": {"input": 0, "output": 0}},
  "scores": {
    "split": "test",
    "by_category": {"R": {"n": 0, "pass": 0, "fail": 0, "undetermined": 0}},
    "overall_unsupported_as_fail": 0.0,
    "overall_supported_only": 0.0
  },
  "judge": null,
  "deviations": []
}
```

- 점수만 단독으로 보고하지 말고 정확도와 함께 **총 비용과 중앙 지연**을 적습니다. 비용·사용량을 모르면 0으로 채우지 말고 비워 둡니다.
- 범주별 통과·실패·미정 수를 모두 적고, 지원하지 않는 기능 때문에 실행하지 않은 문항은 따로 셉니다.
- 규약에서 벗어난 점(시스템 수정, 재시도, 복구한 실패, 수동 개입)은 `deviations`에 적습니다.

### 결과 공유

공개 저장소에서 결과를 모으는 방식은 다음을 권장합니다. 저장소 관리자가 방식을 바꾸면 그 방식을 따릅니다.

1. 결과 폴더를 `results/<시스템>-<모델>-<날짜>/`로 두고 Pull Request로 올립니다.
2. 관리자는 `dataset_sha256`이 현재 릴리스와 같은지, `answers.jsonl`을 `examples/grade_answers.py`로 다시 채점한 결과가 보고한 점수와 같은지 확인합니다.
3. A 과업은 스냅샷이 있으면 `grade_state`로 다시 채점합니다.
