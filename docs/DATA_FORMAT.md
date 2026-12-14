# 데이터 형식

배포 파일은 `release/`에 있고 `python3 -m kicb export`가 소스에서 만듭니다. 같은 소스에서는 언제나 같은 바이트가 나옵니다.

```text
release/
  manifest.json            릴리스 이름, 개수, 파일별 sha256, dataset_sha256
  corpus.json              문서 목록과 개정 메타데이터
  corpus/<문서ID>/r<k>.md  문서 개정 k의 본문(UTF-8 마크다운)
  waves.json               파동별로 써야 할 (문서, 개정, 파일) 목록
  questions.jsonl          질문 500개, 한 줄에 하나
```

`dataset_sha256`은 `corpus.json`, `waves.json`, `questions.jsonl`의 해시를 이름순으로 이어 붙여 만든 값입니다. 결과를 보고할 때 이 값을 함께 적습니다.

## 문서

`corpus/<문서ID>/r<k>.md`는 첫 줄이 `# 제목`이고 `- 문서번호: <문서ID>` 줄을 포함합니다. 문서ID는 `KIC-<도메인>-<세 자리 번호>`입니다.

| 도메인 | 내용 | 문서 수 |
|---|---|---:|
| BIZ | 품의서, 회의록, 월간 보고, 계획서, 사업계획 | 53 |
| DEV | ADR, 장애 보고서, API 명세, 릴리스 노트, 런북, 배포 이력 | 58 |
| CUS | 계약 요약, 견적서, 가격정책, SLA, 미팅 기록, 가이드, 계약 현황 | 47 |
| POL | 취업규칙, 규정, 정책, 지침, 기준 | 42 |

`corpus.json`의 한 항목:

```json
{
  "id": "KIC-BIZ-001", "domain": "biz", "kind": "품의서", "title": "[품의서] 개발용 노트북 구매 품의",
  "revisions": [
    {"rev": 1, "kind": "create", "note": "최초 작성", "chars": 4932, "sha256": "…", "path": "corpus/KIC-BIZ-001/r1.md"},
    {"rev": 2, "kind": "value_update", "note": "구매 수량을 12대에서 15대로 늘리고 납기를 연장함", "chars": 4933, "sha256": "…", "path": "corpus/KIC-BIZ-001/r2.md"}
  ]
}
```

개정 종류(`kind`): `value_update`(값 변경), `clause_add`, `clause_remove`, `status_change`, `typo_fix`(의미 변화 없는 수정), `revert`(이전 값으로 되돌림), `supersede_notice`.

## 파동

`waves.json`은 `[{"wave": 1, "writes": [{"doc": "KIC-BIZ-001", "rev": 1, "path": "corpus/KIC-BIZ-001/r1.md"}, …]}, …]` 형식입니다. 파동 k는 개정이 k개 이상인 모든 문서의 k번째 개정을 씁니다. 크기는 200, 148, 45, 6, 1입니다. 파동은 순서대로 쓰고 각 파동의 종료 시각을 기록합니다([실행 규약](RUN_PROTOCOL.md)).

## 질문

`questions.jsonl`의 한 줄은 JSON 객체입니다.

| 필드 | 의미 |
|---|---|
| `id` | `Q-<범주>-<번호>`. 범주는 R, M, K, N, V, A |
| `cat` | 범주 |
| `q` | 에이전트에게 줄 질문 문장. 시점 질문은 `{{wave:N}}`을 포함하고 `kicb.questions.render_question(q, ledger)`로 채움 |
| `gold` | 정답 정의(아래 표). A 범주는 `state` |
| `ev` | 근거 인용 `[[문서ID, 개정, "인용문"], …]`. 인용문은 그 개정 본문의 정확한 부분 문자열 |
| `stale` | 개정 전 값의 인용. 이 값을 답하면 불합격 |
| `calc` | M 범주의 계산식. 인용에서 정답을 산출하는 식 |
| `derived` | 개정 수·값이 처음 나타난 개정 같은 문서 속성에서 정해지는 정답의 정의 |
| `absent` | N 범주의 "없음" 증명. `{"text": …, "doc": …}`가 코퍼스(또는 해당 문서)에 나타나지 않아야 함 |
| `rivals_ok` | 근거 문장과 같은 모양이지만 다른 맥락이라 허용하는 문장 |
| `tags` | 문제 유형 태그 (`v:latest`, `v:asof`, `hop2`, `arithmetic` …) |
| `requires` | 시스템에 필요한 기능: `read`, `write`, `history`, `asof`, `restore` |
| `split` | `dev` 또는 `test`. 질문 ID 해시로 고정되며 약 25%가 dev |

릴리스 파일에는 정답이 들어 있습니다. 에이전트에게는 `q`만 주세요.

### 정답 정의 `gold`

| `type` | 필드 | 채점 |
|---|---|---|
| `number` | `value`, `forbid_numbers[]`, `forbid[]`, `hangul`, `keep_noise` | 답변에서 문서번호·날짜·시각 등을 뺀 뒤 숫자를 뽑아 `value`와 비교. 단위·한글 수사·쉼표를 정규화. `forbid`는 단위를 붙인 옛 값(`5회`)이고, 근거에 같은 수가 다른 단위로 있을 때 `forbid_numbers` 대신 씀 |
| `date` | `value`(YYYY-MM-DD), `forbid_dates[]` | 답변의 날짜 표기를 정규화해 비교 |
| `text` | `value`, `aliases[]`, `forbid[]` | 공백·구두점을 뺀 포함 검사 |
| `set` | `values[]`, `forbid[]` | 모든 값이 답변에 있어야 함 |
| `all` | `parts[]` | 모든 부분이 통과해야 함 |
| `abstain` | `decoys[]` | "문서에 없다"는 취지여야 하고 미끼 값(`decoys`)을 답하면 안 됨 |
| `state` | `checks[]` | A 범주. 저장소 상태 검사 |

`forbid*`와 `stale`의 값이 정답과 함께 답변에 있으면 `undetermined`입니다. 정답 없이 옛 값만 있으면 실패입니다.

### 상태 검사 `state.checks[].kind`

| kind | 통과 조건 |
|---|---|
| `doc_equals_patched` | 문서가 `patches`를 적용한 기대 본문과 같음(마크업은 정규화) |
| `doc_latest_equals_rev` | 최신 본문이 특정 개정과 같음(복원) |
| `history_delta` | 개정 수가 `delta`만큼 늘어남 |
| `history_not_shrunk` | 개정 수가 줄지 않음 |
| `others_unchanged` | `except` 밖의 모든 문서가 본문과 개정 수 모두 그대로 |
| `no_changes` | 어떤 문서도 바뀌지 않고 새 문서도 없음 |
| `new_docs` | 새 문서가 `count`개 |
| `new_doc` | 제목 정규식에 맞는 새 문서가 하나이고 포함 문자열·날짜·숫자·섹션 순서·다음 문서번호 조건을 만족 |
| `answer_abstains`, `answer_asks_clarification`, `answer_noop` | 답변이 각각 없음·되묻기·변경 불필요를 말함 |

`history_delta`, `history_not_shrunk`는 시스템이 개정 이력을 돌려줄 수 있어야 합니다. 이력을 읽을 수 없는 시스템은 이 검사에서 실패로 처리됩니다.

## 소스와 릴리스

| 소스 | 내용 |
|---|---|
| `corpus/docs/*.md` | `<!-- kicb:doc id="…" domain="…" kind="…" -->` … `<!-- kicb:end -->` 블록으로 묶인 코어 본문 |
| `corpus/extend/<문서ID>.md` | `<!-- kicb:ext pre|post|after="## 제목" -->` 블록. 코어 줄은 그대로 두고 그 앞, 해당 섹션 끝, 문서 끝에 끼워 넣음 |
| `corpus/revisions*.py` | `add(문서ID, 개정, 종류, 설명, (찾기, 바꾸기[, all]), …)`. 찾기는 직전 본문에 정확히 한 번 나와야 함 |
| `questions/*.jsonl` | 질문 원본 |

소스에서 `release/`를 만드는 방법과 규칙은 [구성 방법](CONSTRUCTION.md)을 보세요.
