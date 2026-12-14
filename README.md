# K-IC Benchmark

**Korean Interoperable Context Benchmark** — 한국어 업무 문서와 그 개정 이력을 문서·지식 시스템에 저장한 뒤, 시스템과 모델이 맥락을 제대로 다루는지 재는 데이터셋입니다.

문서 200개, 개정 포함 400개 버전, 질문 500개와 정답·근거 인용, 규칙 기반 채점기, 데이터셋 검증기를 한 저장소에 담았습니다. 표준 라이브러리만 쓰며 모델 호출이나 네트워크가 필요 없습니다.

[English README](README.en.md)

## 무엇을 재는가

가상의 SaaS 회사 '다온플로우'의 사업(BIZ)·개발(DEV)·고객(CUS)·규정(POL) 문서가 저장소에 쌓이고 고쳐집니다. 시스템은 같은 문서를 파동(wave) 단위로 쓴 뒤 질문을 받습니다.

| 범주 | 문항 | 무엇을 보는가 | 예시 |
|---|---:|---|---|
| R 단일 문서 읽기 | 115 | 긴 문서 속 사실 한 가지 찾기 | 2월 월간 업무보고의 서비스 가용률은? |
| M 다문서 종합 | 70 | 여러 문서의 값을 합치거나 계산 | 나래메디칼㈜ 계약의 사용자 수를 요금표에 적용한 월 이용료는? |
| K 한국어 표기 변형 | 54 | 구어체, 단위·표기 차이 | 개인정보 보호 교육은 지금 몇 명이 이수했어요? |
| N 답 없음 | 37 | 문서에 없는 것은 없다고 답하기 | 해든화학㈜ 계약의 계약 기간은? (문서에 없음) |
| V 버전 관리 | 168 | 최신·과거 시점·변경 내역 구분 | 4월 7일 주간 회의록에서 'DB 인덱스 점검 보고'의 현재 기한은? |
| A 행동·쓰기 과업 | 56 | 문서를 정확히 고치거나 새로 만들기 | 미팅 기록의 파일럿 사용자 수를 30명으로 바꿔줘 |

모든 정답은 특정 문서·개정의 원문 인용(`ev`)에서 도출되고, 개정 전 값(`stale`)을 답하면 불합격입니다. 정답이 문서에서 나오는지, 질문이 정답을 담고 있지 않은지, 새로 쓴 본문이 정답을 흔들지 않는지는 `python3 -m kicb`가 검사합니다.

## 데이터셋

| 구분 | 값 |
|---|---|
| 문서 | 200개 (BIZ 53, DEV 58, CUS 47, POL 42), 43개 문서 종류 |
| 개정 | 문서당 1~5개 버전, 총 400개 |
| 쓰기 파동 | 5개. k번째 개정은 k번째 파동에 쓴다 (파동 크기 200 / 148 / 45 / 6 / 1) |
| 질문 | 500개 (dev 101 · test 399, 질문 ID로 고정된 분할) |
| 문서 길이 | 최신 버전 기준 중앙값 약 4,760자 (최소 3,550자, 최대 9,217자) |
| 분량 | 현재 버전 본문 약 58만 토큰, 개정 400개 전체 약 118만 토큰 (`o200k_base`) |
| 언어 | 한국어, 가상 데이터 |

- 개정 본문은 정확한 찾기·바꾸기 패치로 만들어서 어느 시스템에 넣어도 바이트 단위로 같습니다.
- 질문 중 27개는 `{{wave:N}}` 자리표시자를 가진 시점 질문입니다. 실행 기록의 파동 종료 시각으로 채워서 시스템의 시점 조회 기능을 같은 조건에서 비교합니다.

## 동작 방식

1. **파동 쓰기.** 러너가 `release/waves.json`의 파동 1~5를 순서대로 에이전트에 보내 문서 시스템에 저장하게 합니다. 파동 k는 문서마다 k번째 개정을 씁니다. 각 파동이 끝난 시각을 파동 기록(wave ledger)에 남깁니다.
2. **질문.** 질문마다 새 대화를 열어 질문 문장만 줍니다(시점 질문은 파동 기록으로 시각을 채움). 정답·근거·태그는 에이전트에게 주지 않습니다.
3. **채점.** R·M·K·N·V는 최종 답변을 `kicb.graders.grade_answer`로, A는 시스템에서 읽은 문서 상태 전후를 `grade_state`로 채점합니다. 결과는 통과·실패·미정입니다.
4. **보고.** `package`가 범주별 점수, 설정, 비용, 파동 기록과 전체 대화 기록을 `submission.zip`으로 묶습니다([보고 형식](docs/RUN_PROTOCOL.md#6-결과-보고)).

DolphinBench와 같은 구조입니다. 러너(`harness/`)가 데이터 순회, 질문 제시, 채점, 패키징을 맡고, 참가자는 자기 에이전트와 문서 시스템을 잇는 어댑터 메서드만 구현합니다([연결 규약](docs/DRIVER_CONTRACT.md)). 시스템을 읽고 되돌리는 `snapshot()`과 `restore()`는 이 저장소에서 추가된 메서드입니다.

## 빠른 시작

Python 3.11 이상이 필요합니다(3.11, 3.12, 3.15에서 확인). 설치할 패키지는 없습니다.

```bash
git clone https://github.com/thegram-one/k-ic-benchmark.git
cd k-ic-benchmark

python3 -m kicb            # 데이터셋 검증: 오류 0이어야 함
python3 -m unittest discover -s tests -t .
python3 examples/grade_answers.py --oracle   # 채점기 자체 점검: 기준 답으로 R/M/K/N/V 444문항 모두 통과
```

Python에서 바로 읽기:

```python
import json
from kicb.corpus import load_corpus
from kicb.questions import load_questions, render_question

corpus = load_corpus()                      # 문서, 개정
doc = corpus.docs["KIC-BIZ-003"]
print(doc.title, len(doc.revisions), doc.latest.body[:80])

questions = load_questions()                # 500문항 (정답 포함)
q = next(q for q in questions if q["id"] == "Q-V-165")
print(render_question(q, {1: "2026-12-14T12:00:00+09:00"}))   # 시점 질문에 파동 시각 채우기
```

배포용 파일은 `release/`에 있습니다(문서 개정별 마크다운, `corpus.json`, `waves.json`, `questions.jsonl`, `manifest.json`). 자세한 필드는 [데이터 형식](docs/DATA_FORMAT.md)을 보세요.

## 내 시스템 평가하기

```bash
python3 -m harness.runner init                           # my_harness.py와 run.json 생성
# my_harness.py의 TODO 메서드를 구현 (에이전트와 문서 시스템 연결)
python3 -m harness.runner prepare                        # 릴리스 검증, 어댑터 identity 저장
python3 -m harness.runner ingest --confirm-paid-calls    # 파동 1~5, 쓰기 400회
python3 -m harness.runner evaluate --confirm-paid-calls  # 질문 444개와 A 과업 56개
python3 -m harness.runner package                        # tmp/my-agent/submission.zip
```

어댑터가 구현할 메서드, 기록 형식, 비용 집계, 재개 규칙은 [연결 규약](docs/DRIVER_CONTRACT.md), 평가 규칙과 결과 보고는 [실행 규약](docs/RUN_PROTOCOL.md)에 있습니다. 모델 없이 러너 전체를 돌려 보려면 [오프라인 예제](examples/offline_adapter.py)를 쓰세요. 에이전트 답변만 오프라인으로 채점하려면 `python3 examples/grade_answers.py answers.jsonl`을 쓸 수 있습니다.

dev 분할(101문항)로 프롬프트와 도구를 맞추고, 점수는 test 분할(399문항)로 보고하는 것을 권장합니다. test 정답도 공개되어 있으므로 이 데이터로 학습하거나 정답을 프롬프트에 넣지 마세요.

## 확장하기

문서, 개정, 질문은 모두 소스로 관리하고, 릴리스 파일은 소스에서 내보냅니다.

```bash
python3 -m kicb brief KIC-DEV-014   # 문서의 코어 본문, 이후 개정, 질문이 의존하는 문장, 금지 문자열
python3 -m kicb KIC-DEV-014         # 해당 문서에 대한 검증 오류만 출력
python3 -m kicb export              # 검증 통과 시 release/ 재생성 (결과는 결정적)
```

문서·개정·질문을 추가하는 절차와 검증 규칙은 [구성 방법](docs/CONSTRUCTION.md#4-확장하기)에 있습니다. 릴리스 파일(`release/`)은 직접 고치지 말고 `export`로 만드세요. 변경 후에는 `dataset_sha256`이 바뀌므로 릴리스 버전(`kicb/__init__.py`의 `RELEASE`)을 올립니다.

## 저장소 구성

| 경로 | 내용 |
|---|---|
| `corpus/docs/` | 문서 코어 본문(1번째 개정) |
| `corpus/extend/` | 코어 본문 앞·중간·끝에 끼워 넣는 확장 본문 |
| `corpus/revisions*.py` | 개정 패치(찾기·바꾸기) |
| `corpus/series.py`, `corpus/ledgers.py` | 주간 회의록·계약 요약·장부 문서 생성기 |
| `questions/*.jsonl` | 질문, 정답, 근거 인용 |
| `kicb/` | 로더, 검증기, 채점기, 내보내기, `brief` 도구 |
| `harness/` | 참가자 러너: 어댑터 계약, 재개 가능한 실행, 제출 패키징 |
| `release/` | 내보낸 배포 파일과 `manifest.json` |
| `examples/` | 하네스 템플릿, 오프라인 어댑터, 오프라인 채점 예시 |
| `tests/` | 채점기·릴리스·러너 자체 점검 |
| `docs/` | 데이터 형식, 연결 규약, 실행 규약, 구성 방법 |

## 한계

- 한 가상 회사의 한국어 문서입니다. 법률·의료 같은 다른 분야나 영어는 다루지 않습니다.
- 문서 본문은 LLM(Claude)의 도움으로 썼습니다. 규칙 기반 검증기가 정답 보호와 형식을 보장하지만 모든 의미 모순을 잡지는 못합니다. 오류를 발견하면 이슈로 알려 주세요.
- 문서 저장소에 쓰고 읽고 고치는 능력을 재며, 에이전트가 모의 앱을 호출하는 행동 평가는 아닙니다.
- 질문마다 "이력을 주면 풀리고 주지 않으면 못 푼다"를 모델 실행으로 확인하는 인증은 아직 하지 않았습니다. 자세한 내용은 [구성 방법](docs/CONSTRUCTION.md#3-검증기가-보장하는-것과-보장하지-않는-것)에 있습니다.

## 라이선스

[Apache License 2.0](LICENSE).
