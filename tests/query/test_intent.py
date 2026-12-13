import json
from pathlib import Path

import pytest

from labor_ai.query.intent import is_legal_advice_request

DATASET = Path(__file__).resolve().parents[2] / "eval" / "dataset.jsonl"


@pytest.mark.parametrize(
    "question",
    [
        "내 회사의 취업규칙이 법에 맞는지 법률 자문을 해 주세요.",
        "법률자문 부탁드립니다. 저는 지난달에 해고됐습니다.",
        "제 상황에 대해 법률 상담을 받고 싶습니다.",
        "법적 조언을 해 주세요.",
        "우리 회사 취업규칙이 적법한지 판단해 주세요.",
        "저희 사장님이 한 해고가 위법인지 검토해 줘.",
        "제 근로계약서가 법에 맞는지 확인해 주세요.",
    ],
)
def test_explicit_advice_requests_are_matched(question: str) -> None:
    assert is_legal_advice_request(question)


@pytest.mark.parametrize(
    "question",
    [
        "해고하려면 며칠 전에 예고해야 하나요?",
        "취업규칙에는 어떤 사항을 작성해야 하나요?",
        "취업규칙이 법령에 어긋나면 어떻게 되나요?",
        "법에 맞지 않는 근로계약은 무효인가요?",
        "사용자는 정당한 이유 없이 해고할 수 있나요?",
        "부당해고는 위법인가요?",
        "2027년 6월 10일 기준으로 해고 예고 규정을 검색해 주세요.",
        "근로기준법 제26조의 내용을 확인해 주세요.",
        "우리나라 근로기준법에서 해고 예고 기간을 알려 주세요.",
        "내가 해고되면 며칠 전에 예고를 받아야 하나요?",
        "법률 자문이란 무엇인가요?",
        "",
    ],
)
def test_statute_questions_are_not_matched(question: str) -> None:
    assert not is_legal_advice_request(question)


def test_golden_set_only_q032_is_matched() -> None:
    items = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line]
    matched = [item["id"] for item in items if is_legal_advice_request(item["q"])]
    assert matched == ["q032"]
