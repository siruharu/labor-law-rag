import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from labor_ai.db.models import DocumentVersion, LegalDocument, Source
from labor_ai.query.coverage import named_laws, search_scope, unindexed_named_laws

DATASET = Path(__file__).resolve().parents[2] / "eval" / "dataset.jsonl"

# A reference date on which neither the development database nor an empty one has any
# ready version, so the fixture rows below are the only searchable statutes.
AS_OF = date(2001, 6, 1)


def seed_ready_law(session, law_name: str, index_state: str = "ready") -> None:
    source = Source(
        name=f"coverage-{law_name}", base_url="https://example.test", created_at=datetime.now(UTC)
    )
    document = LegalDocument(source=source, law_id=f"coverage-{law_name}", law_name_kr=law_name)
    version = DocumentVersion(
        document=document,
        mst=f"coverage-{law_name}",
        promulgated_date=date(2001, 1, 1),
        effective_date=date(2001, 1, 1),
        end_date=date(2002, 1, 1),
        source_url="https://example.test/coverage",
        raw_source_hash="a" * 64,
        norm_source_hash="b" * 64,
        fetched_at=datetime.now(UTC),
        index_state=index_state,
    )
    session.add_all([source, document, version])
    session.flush()


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("산업재해보상보험법상 업무상 재해 인정 기준은 무엇인가요?", ["산업재해보상보험법"]),
        ("근로자퇴직급여 보장법에 따른 퇴직금 계산 방법을 알려 주세요.", ["근로자퇴직급여 보장법"]),
        ("근로자퇴직급여보장법의 퇴직금", ["근로자퇴직급여 보장법"]),
        ("산재보험법에서 요양급여란?", ["산업재해보상보험법"]),
        ("근로기준법 제26조의 내용은?", ["근로기준법"]),
        ("근로기준법 시행령 제7조는 무엇인가요?", ["근로기준법 시행령"]),
        ("근로기준법시행규칙 별표를 알려 주세요.", ["근로기준법 시행규칙"]),
        ("최저임금법과 근로기준법의 관계는?", ["최저임금법", "근로기준법"]),
        (
            "남녀고용평등과 일·가정 양립 지원에 관한 법률의 육아휴직",
            ["남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률"],
        ),
        (
            "노동조합법과 노동조합 및 노동관계조정법은 같은 법인가요?",
            ["노동조합 및 노동관계조정법"],
        ),
    ],
)
def test_named_laws_recognises_known_statutes(question: str, expected: list[str]) -> None:
    assert named_laws(question) == expected


@pytest.mark.parametrize(
    "question",
    [
        "해고하려면 며칠 전에 예고해야 하나요?",
        "최저임금은 올해 얼마인가요?",
        "퇴직금 계산 방법을 알려 주세요.",
        "산업재해를 당하면 해고할 수 있나요?",
        "부당해고는 위법인가요?",
        "노동법에서 해고 예고는 어떻게 정하나요?",
        "공인노무사 시험의 합격 기준과 과목별 배점은 어떻게 되나요?",
        "",
    ],
)
def test_questions_without_a_statute_name_are_not_gated(question: str) -> None:
    assert named_laws(question) == []


def test_golden_set_statute_names() -> None:
    items = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line]
    named = {item["id"]: named_laws(item["q"]) for item in items}

    assert {key: value for key, value in named.items() if value} == {
        "q022": ["근로기준법"],
        "q025": ["근로기준법"],
        "q027": ["근로자퇴직급여 보장법"],
        "q028": ["산업재해보상보험법"],
        "q029": ["근로기준법"],
        "q030": ["근로기준법"],
        "q033": ["남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률"],
        "q034": ["최저임금법 시행령"],
        "q036": ["근로기준법 시행령"],
        "q037": ["남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률 시행령"],
        "q038": ["고용보험법"],
        "q051": ["최저임금법"],
        "q053": ["근로자퇴직급여 보장법"],
        "q056": ["근로기준법"],
        "q057": ["근로자퇴직급여 보장법"],
    }
    # Every answerable item names no statute, or only statutes of the indexed MVP set, and
    # its gold citations fall inside the search scope its own wording produces.
    for item in items:
        if item["must_refuse"]:
            continue
        assert set(named[item["id"]]) <= INDEXED_MVP_LAWS
        scope = search_scope(item["q"])
        if scope:
            assert {gold["law_name"] for gold in item["gold_citations"]} <= set(scope)


INDEXED_MVP_LAWS = {
    f"{act}{suffix}"
    for act in (
        "근로기준법",
        "최저임금법",
        "남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률",
        "근로자퇴직급여 보장법",
    )
    for suffix in ("", " 시행령", " 시행규칙")
}


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        # An act brings its decree and rule.
        (
            "근로기준법 제36조를 위반하면 어떤 처벌을 받나요?",
            ["근로기준법", "근로기준법 시행령", "근로기준법 시행규칙"],
        ),
        # A decree or rule stands alone: the act is not added.
        ("근로기준법 시행령 제27조의2는 무엇인가요?", ["근로기준법 시행령"]),
        ("최저임금법 시행규칙의 서식은?", ["최저임금법 시행규칙"]),
        # Several statutes give the union, in order of appearance.
        (
            "최저임금법 시행령과 근로기준법의 관계는?",
            ["최저임금법 시행령", "근로기준법", "근로기준법 시행령", "근로기준법 시행규칙"],
        ),
        # Abbreviations and spacing variants resolve to the canonical name.
        (
            "퇴직급여법상 퇴직금은?",
            [
                "근로자퇴직급여 보장법",
                "근로자퇴직급여 보장법 시행령",
                "근로자퇴직급여 보장법 시행규칙",
            ],
        ),
        (
            "남녀고용평등과 일·가정 양립 지원에 관한 법률 시행령은?",
            ["남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률 시행령"],
        ),
        ("근로 기준법 시행 규칙의 서식은?", ["근로기준법 시행규칙"]),
        # Naming the act and its own decree does not duplicate the decree.
        (
            "근로기준법과 근로기준법 시행령의 차이는?",
            ["근로기준법", "근로기준법 시행령", "근로기준법 시행규칙"],
        ),
        # No known statute named: no limit.
        ("해고하려면 며칠 전에 예고해야 하나요?", []),
        ("제26조는 무엇인가요?", []),
    ],
)
def test_search_scope(question: str, expected: list[str]) -> None:
    assert search_scope(question) == expected


@pytest.mark.db
def test_named_statute_without_index_is_reported(db_session) -> None:
    seed_ready_law(db_session, "근로기준법")

    assert unindexed_named_laws(
        db_session, "산업재해보상보험법상 업무상 재해 인정 기준은 무엇인가요?", AS_OF
    ) == ["산업재해보상보험법"]
    # The decree is a different statute from the act it belongs to.
    assert unindexed_named_laws(db_session, "근로기준법 시행령 제7조는?", AS_OF) == [
        "근로기준법 시행령"
    ]


@pytest.mark.db
def test_indexed_or_unnamed_statutes_keep_the_normal_flow(db_session) -> None:
    seed_ready_law(db_session, "근로기준법")
    seed_ready_law(db_session, "근로자퇴직급여 보장법")

    assert unindexed_named_laws(db_session, "근로기준법 제26조의 내용은?", AS_OF) == []
    assert unindexed_named_laws(db_session, "해고하려면 며칠 전에 예고해야 하나요?", AS_OF) == []
    # Stored and asked with different spacing.
    assert unindexed_named_laws(db_session, "근로자퇴직급여보장법의 퇴직금은?", AS_OF) == []
    # One indexed statute among the named ones is enough to search.
    assert unindexed_named_laws(db_session, "최저임금법과 근로기준법의 관계는?", AS_OF) == []


@pytest.mark.db
def test_gate_defers_to_out_of_coverage_when_nothing_is_searchable(db_session) -> None:
    # No ready version on the date at all: the normal flow must report out_of_coverage.
    assert unindexed_named_laws(db_session, "산업재해보상보험법의 요양급여는?", AS_OF) == []
    seed_ready_law(db_session, "근로기준법", index_state="pending")
    assert unindexed_named_laws(db_session, "산업재해보상보험법의 요양급여는?", AS_OF) == []
    # Outside the fixture's validity period.
    seed_ready_law(db_session, "최저임금법")
    assert (
        unindexed_named_laws(db_session, "산업재해보상보험법의 요양급여는?", date(2003, 1, 1)) == []
    )
