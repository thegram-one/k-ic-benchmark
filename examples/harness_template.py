"""K-IC Benchmark 하네스 템플릿: TODO 메서드를 채워 에이전트와 문서 시스템을 연결합니다.

`python -m harness.runner init`이 이 파일을 `my_harness.py`로 복사합니다. 문서 순회, 질문 제시, 채점, 제출 패키징은
러너가 맡습니다. 여기서는 에이전트가 쓰는 도구(MCP 등)와 문서 시스템을 연결하는 부분만 구현합니다.
자격 증명은 환경 변수에 두고 이 파일이나 제출물에 넣지 마세요.
"""
from __future__ import annotations

from pathlib import Path

from harness.adapter import Interaction, InteractionRecord
from kicb.graders import DocState, Snapshot


class BenchmarkHarness:
    def __init__(self, options: dict, work_dir: Path):
        # 생성자와 identity()는 로컬에서만 동작해야 합니다(네트워크 호출 금지).
        self.options = options
        self.work_dir = work_dir

    def identity(self) -> dict:
        """문서 시스템·모델·하네스 버전과 설정을 JSON으로. 자격 증명은 제외."""
        # TODO
        raise NotImplementedError

    def run_interaction(self, request: Interaction) -> InteractionRecord:
        """새 대화 하나를 실행합니다.

        request.message를 한 글자도 바꾸지 말고 새 대화의 유일한 사용자 메시지로 보내세요.
        - request.phase == "ingestion": 메시지에 문서 본문이 들어 있습니다. 에이전트가 문서 시스템에 저장하게 합니다.
        - request.phase == "questions": 에이전트가 문서 시스템을 검색·읽어서 답합니다.
        - request.phase == "tasks": 에이전트가 문서 시스템에서 문서를 고치거나 만듭니다.
        정답, 근거, 채점 기준은 에이전트에게 주지 마세요(러너는 주지 않습니다).

        InteractionRecord(settings, messages)를 돌려주세요. messages에는 시스템 프롬프트, 가져온 문맥, 어시스턴트 응답,
        도구 호출과 결과를 실제로 본 그대로 담고, 모든 어시스턴트 응답에 API가 보고한 usage
        {"input_tokens": int, "output_tokens": int}를 붙입니다. 추정값을 쓰지 마세요.
        """
        # TODO
        raise NotImplementedError

    def freeze(self, label: str) -> dict:
        """한 파동의 쓰기가 모두 끝난 뒤(색인·비동기 처리 포함) 호출됩니다. 상태를 식별하는 JSON을 돌려주세요."""
        # TODO: 비동기 쓰기가 끝날 때까지 기다리고, 문서 수·본문 해시 같은 체크포인트 정보를 돌려줍니다.
        raise NotImplementedError

    def verify_checkpoint(self, label: str, checkpoint: dict) -> None:
        """문서 시스템이 체크포인트와 다르면 예외를 던집니다. 질문에 답하는 동안 문서가 바뀌지 않았는지 확인하는 데 쓰입니다."""
        # TODO
        raise NotImplementedError

    def restore(self, label: str, checkpoint: dict) -> None:
        """A 과업 전에 문서 시스템을 체크포인트 상태로 되돌립니다."""
        # TODO
        raise NotImplementedError

    def snapshot(self) -> Snapshot:
        """에이전트가 아니라 시스템에서 직접 읽어 코퍼스 문서 전체의 상태를 돌려줍니다.

        core: {문서ID: DocState(문서ID, 제목, 최신 본문, 개정 본문 목록 또는 None)} — 코퍼스 문서 200개 모두
        extra: 코퍼스 밖에서 새로 생긴 문서 [DocState("", 제목, 본문)]
        읽을 수 없는 시스템이면 NotImplementedError를 던지세요. 그러면 A 과업은 미지원(실패)으로 기록됩니다.
        """
        # TODO
        raise NotImplementedError

    def total_cost_usd(self, phase: str) -> float:
        """phase("ingestion" 또는 "tests") 전체 비용(USD): 에이전트 호출, 문서 시스템 처리, 재시도, 백그라운드 작업.

        채점과 인프라는 제외합니다. 실행기를 다시 돌리지 않고 저장된 사용량 기록에서 계산하세요.
        """
        # TODO
        raise NotImplementedError
