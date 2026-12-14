import json
from pathlib import Path

from labor_ai.ingest.normalizer import normalize_law
from labor_ai.ingest.parser import LawParser

FIXTURES = Path(__file__).parents[1] / "fixtures" / "lawgokr"


def test_parser_contract_normalizes_articles_and_paragraph_shapes() -> None:
    raw = (FIXTURES / "body.json").read_bytes()
    parsed = LawParser().parse(raw)
    normalized, raw_hash, norm_hash = normalize_law(parsed, raw)

    assert raw_hash != norm_hash
    assert [(item.article_no, item.paragraph_no) for item in normalized.provisions] == [
        ("1", None),
        ("26", None),
        ("43-2", "①"),
        ("43-2", "②"),
        ("43-2", "③"),
        ("43-2", "④"),
        ("43-2", "⑤"),
        ("110", None),
    ]
    assert "30일 전에 예고" in normalized.provisions[1].text
    assert "징역" in normalized.provisions[7].text
    retirement = LawParser().parse((FIXTURES / "retirement_body.json").read_bytes())
    assert "가. 투자목표시점" in retirement.provisions[0].text
    assert "①" in normalized.provisions[2].text
    assert "ㆍ" in normalized.provisions[1].text
    assert len(raw_hash) == len(norm_hash) == 64
    json.loads(raw)


def test_parser_preserves_retirement_law_subitems() -> None:
    raw = (FIXTURES / "retirement_body.json").read_bytes()
    parsed = LawParser().parse(raw)
    normalized, _, _ = normalize_law(parsed, raw)

    assert "가. 투자목표시점" in normalized.provisions[0].text
    assert "나. 투자위험이 상이한 다양한 자산" in normalized.provisions[0].text


def _law(article: dict[str, object]) -> dict[str, object]:
    return {
        "법령": {
            "기본정보": {
                "법령ID": "1",
                "법령명_한글": "시험법",
                "공포일자": "20260101",
                "시행일자": "20260101",
            },
            "조문": {"조문단위": [article]},
        }
    }


def test_parser_joins_subitem_text_given_as_nested_lists() -> None:
    # Shape seen in 남녀고용평등법 시행규칙 제11조: a 목 with numbered sub-entries.
    article = {
        "조문번호": "11",
        "조문여부": "조문",
        "조문제목": "계획의 제출",
        "조문내용": "제11조(계획의 제출) 다음 각 호의 사항을 제출한다.",
        "항": {
            "호": [
                {
                    "호번호": "3.",
                    "호내용": "3. 다음 각 목의 사항",
                    "목": [
                        {
                            "목번호": "가.",
                            "목내용": [["가. 개선 계획", "      1) 취업규칙의 개선"]],
                        },
                        {"목번호": "나.", "목내용": "나. 추진 일정"},
                    ],
                }
            ]
        },
    }

    parsed = LawParser().parse(_law(article))
    normalized, _, _ = normalize_law(parsed, b"{}")

    assert [item.text for item in normalized.provisions] == [
        "다음 각 호의 사항을 제출한다. 3. 다음 각 목의 사항 "
        "가. 개선 계획 1) 취업규칙의 개선 나. 추진 일정"
    ]
    assert "[" not in normalized.provisions[0].text


def test_parser_rejects_text_fields_of_unknown_type() -> None:
    article = {
        "조문번호": "1",
        "조문여부": "조문",
        "조문내용": "제1조(목적) 본문",
        "항": {"항내용": {"x": 1}},
    }

    try:
        LawParser().parse(_law(article))
    except ValueError as error:
        assert "unexpected text value type" in str(error)
    else:
        raise AssertionError("expected ValueError")
