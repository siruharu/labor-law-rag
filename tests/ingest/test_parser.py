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
