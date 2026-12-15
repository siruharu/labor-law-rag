import dataclasses
from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from labor_ai.core.config import Settings
from labor_ai.db.models import (
    Chunk,
    ChunkEmbedding,
    DocumentVersion,
    Embedding,
    LegalDocument,
    Provision,
    Source,
)
from labor_ai.embedding.ollama_bge_m3 import model_version_from_settings
from labor_ai.retrieve.pgvector import (
    ContextPacker,
    ModelVersionMismatchError,
    RetrievedChunk,
    Retriever,
    is_sanction_title,
    referenced_articles,
)


def _model_version() -> str:
    settings = Settings()
    return model_version_from_settings(settings, settings.tokenizer_revision)


def _seed_retrieval_data(db_session) -> tuple[int, int]:
    model_version = _model_version()
    source = Source(
        name="retrieve-fixture",
        base_url="https://example.test",
        created_at=datetime.now(UTC),
    )
    document = LegalDocument(
        source=source,
        law_id="retrieve-fixture",
        law_name_kr="검색 테스트법",
    )
    first = DocumentVersion(
        document=document,
        mst="retrieve-v1",
        promulgated_date=date(2026, 1, 1),
        effective_date=date(2026, 1, 1),
        end_date=date(2027, 1, 1),
        source_url="https://example.test/v1",
        raw_source_hash="a" * 64,
        norm_source_hash="b" * 64,
        fetched_at=datetime.now(UTC),
        index_state="ready",
    )
    second = DocumentVersion(
        document=document,
        mst="retrieve-v2",
        promulgated_date=date(2027, 1, 1),
        effective_date=date(2027, 1, 1),
        source_url="https://example.test/v2",
        raw_source_hash="c" * 64,
        norm_source_hash="d" * 64,
        fetched_at=datetime.now(UTC),
        index_state="ready",
    )
    db_session.add_all([first, second])
    db_session.flush()
    for version in (first, second):
        for index in range(12):
            provision = Provision(
                version_id=version.id,
                article_no=str(index + 1),
                text=f"검색 fixture {version.id} {index}",
            )
            db_session.add(provision)
            db_session.flush()
            chunk = Chunk(
                provision_id=provision.id,
                version_id=version.id,
                text=provision.text,
                token_count=5,
            )
            embedding = Embedding(
                model_version=model_version,
                dim=1024,
                vector=[1.0] + [0.0] * 1023,
                created_at=datetime.now(UTC),
            )
            db_session.add_all([chunk, embedding])
            db_session.flush()
            db_session.add(
                ChunkEmbedding(
                    chunk_id=chunk.id,
                    embedding_id=embedding.id,
                    model_version=model_version,
                    active=True,
                    created_at=datetime.now(UTC),
                )
            )
    db_session.flush()
    return first.id, second.id


def _chunk(version_id: int, article_no: str, tokens: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=version_id,
        version_id=version_id,
        law_name="테스트법",
        article_no=article_no,
        paragraph_no=None,
        effective_date=date(2026, 1, 1),
        end_date=None,
        source_url="https://example.test",
        text="본문",
        token_count=tokens,
        distance=0.1,
        similarity=0.9,
    )


def _paragraph(chunk_id: int, article_no: str, paragraph_no: str | None) -> RetrievedChunk:
    return dataclasses.replace(
        _chunk(1, article_no, 1), chunk_id=chunk_id, paragraph_no=paragraph_no
    )


def _packer_settings(seed: int = 5, max_chunks: int = 8, num_ctx: int = 400) -> Settings:
    return Settings(
        llm_num_ctx=num_ctx,
        llm_system_prompt_reserve=2,
        llm_max_output_tokens=4,
        chunk_input_max_tokens=2,
        chunk_split_threshold=1,
        context_seed_chunks=seed,
        context_max_chunks=max_chunks,
    )


Q022_RANKED = [
    ("33", "①"),
    ("37", "①"),
    ("43-2", "①"),
    ("36", None),
    ("107", "②"),
    ("107", "①"),
    ("33", "⑦"),
    ("43", "②"),
    ("33", "⑧"),
    ("43", "①"),
]


def _q022() -> list[RetrievedChunk]:
    # Golden-set q022: the retrieval order measured for the unpaid-wage penalty question.
    # Article 107 paragraph 2 ranks 5th and paragraph 1 (the penalty itself) 6th, so a plain
    # top-5 cut drops the paragraph that answers the question.
    return [
        _paragraph(index, article, paragraph)
        for index, (article, paragraph) in enumerate(Q022_RANKED, start=1)
    ]


def test_context_packer_keeps_sibling_paragraph_ranked_below_the_cut() -> None:
    packed = ContextPacker(_packer_settings(seed=5, max_chunks=8), LlmCounter()).pack(_q022(), 1, 2)

    # The five ranked picks stay in rank order; siblings of picked articles follow, also in
    # rank order. Article 43 has no pick above the cut, so its paragraphs are not added.
    assert [(item.article_no, item.paragraph_no) for item in packed] == [
        ("33", "①"),
        ("37", "①"),
        ("43-2", "①"),
        ("36", None),
        ("107", "②"),
        ("107", "①"),
        ("33", "⑦"),
        ("33", "⑧"),
    ]


@pytest.mark.parametrize(("max_chunks", "expected"), [(5, 5), (6, 6), (7, 7), (8, 8), (9, 8)])
def test_context_max_chunks_is_a_hard_cap(max_chunks: int, expected: int) -> None:
    packed = ContextPacker(_packer_settings(seed=5, max_chunks=max_chunks), LlmCounter()).pack(
        _q022(), 1, 2
    )

    assert len(packed) == expected <= max_chunks
    # The ranked picks are never displaced, whatever the cap.
    assert [item.chunk_id for item in packed[:5]] == [1, 2, 3, 4, 5]
    # With one free slot the sibling that comes in is the best-ranked one: article 107 (1).
    if max_chunks >= 6:
        assert (packed[5].article_no, packed[5].paragraph_no) == ("107", "①")


def test_context_seed_chunks_limits_ranked_picks() -> None:
    packed = ContextPacker(_packer_settings(seed=2, max_chunks=8), LlmCounter()).pack(_q022(), 1, 2)

    # Two picks (articles 33 and 37); only article 33 has siblings in the retrieved set.
    assert [(item.article_no, item.paragraph_no) for item in packed] == [
        ("33", "①"),
        ("37", "①"),
        ("33", "⑦"),
        ("33", "⑧"),
    ]


def test_settings_reject_seed_above_max_and_oversized_seed_budget() -> None:
    with pytest.raises(ValueError, match="context_seed_chunks must not exceed"):
        Settings(context_seed_chunks=6, context_max_chunks=5)
    # Worst case of the ranked picks must fit: 6 * 512 + 512 + 1024 > 4096.
    with pytest.raises(ValueError, match="context token budget"):
        Settings(context_seed_chunks=6, context_max_chunks=8)
    defaults = Settings()
    assert (defaults.context_seed_chunks, defaults.context_max_chunks) == (5, 8)


def test_context_packer_siblings_respect_token_budget_and_evict_nothing() -> None:
    ranked = [
        _paragraph(1, "1", None),
        _paragraph(2, "2", "①"),
        _paragraph(3, "3", None),
        _paragraph(4, "2", "②"),
        _paragraph(5, "2", "③"),
    ]
    # Three ranked picks, cap of five; the token budget (3 tokens per chunk) has room for
    # only one sibling.
    settings = _packer_settings(seed=3, max_chunks=5, num_ctx=2 + 4 + 1 + 12)

    packed = ContextPacker(settings, LlmCounter()).pack(ranked, question_tokens=1, system_tokens=2)

    assert [item.chunk_id for item in packed] == [1, 2, 3, 4]
    assert sum(LlmCounter().count(item.text) for item in packed) <= 12

    # No spare tokens: the ranked picks are kept as they are.
    tight = _packer_settings(seed=3, max_chunks=5, num_ctx=2 + 4 + 1 + 9)
    packed = ContextPacker(tight, LlmCounter()).pack(ranked, question_tokens=1, system_tokens=2)
    assert [item.chunk_id for item in packed] == [1, 2, 3]


def test_context_packer_without_siblings_keeps_rank_order() -> None:
    ranked = [_paragraph(index, str(index), None) for index in range(1, 8)]

    packed = ContextPacker(_packer_settings(), LlmCounter()).pack(ranked, 1, 2)

    assert [item.chunk_id for item in packed] == [1, 2, 3, 4, 5]


class LlmCounter:
    def count(self, value: str) -> int:
        return len(value.split()) * 3


def test_context_packer_respects_token_budget_and_deduplicates_article() -> None:
    settings = Settings(
        llm_num_ctx=20,
        llm_system_prompt_reserve=2,
        llm_max_output_tokens=4,
        chunk_input_max_tokens=2,
        chunk_split_threshold=1,
        context_max_chunks=5,
    )

    first = _chunk(1, "1", 10)
    same_provision_other_paragraph = _chunk(2, "1", 2)
    packed = ContextPacker(settings, LlmCounter()).pack(
        [first, same_provision_other_paragraph, _chunk(1, "1", 4)],
        question_tokens=1,
        system_tokens=2,
    )

    assert [item.chunk_id for item in packed] == [1, 2]
    assert sum(LlmCounter().count(item.text) for item in packed) <= 13


@pytest.mark.db
def test_search_filters_as_of_and_returns_exact_k_under_hnsw(db_session) -> None:
    first_id, second_id = _seed_retrieval_data(db_session)
    before = db_session.scalar(text("SHOW enable_seqscan"))
    db_session.execute(text("SET LOCAL enable_seqscan = off"))
    retriever = Retriever(db_session, Settings(), _model_version())
    vector = [1.0] + [0.0] * 1023

    old = retriever.search(vector, date(2026, 12, 10), 10)
    new = retriever.search(vector, date(2027, 6, 10), 10)
    absent = retriever.search(vector, date(2020, 1, 1), 10)

    assert old.status == new.status == "ok"
    assert len(old.results) == len(new.results) == 10
    assert {item.version_id for item in old.results} == {first_id}
    assert {item.version_id for item in new.results} == {second_id}
    assert absent.status == "no_eligible_versions"
    assert absent.eligible_versions == 0
    assert all(item.similarity == pytest.approx(1 - item.distance) for item in old.results)
    assert before == "on"


@pytest.mark.db
def test_search_does_not_change_planner_setting(db_session) -> None:
    _seed_retrieval_data(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())
    before = db_session.scalar(text("SHOW enable_seqscan"))

    retriever.search([1.0] + [0.0] * 1023, date(2026, 12, 10), 1)

    assert db_session.scalar(text("SHOW enable_seqscan")) == before == "on"


@pytest.mark.db
def test_search_rejects_model_mismatch_and_threshold(db_session) -> None:
    _seed_retrieval_data(db_session)
    settings = Settings(similarity_threshold=1.0)
    vector = [0.0, 1.0] + [0.0] * 1022
    retriever = Retriever(db_session, settings, _model_version())

    result = retriever.search(vector, date(2026, 12, 10), 10)
    assert result.status == "below_threshold"

    with pytest.raises(ModelVersionMismatchError):
        Retriever(db_session, Settings(), "wrong-model").search(vector, date(2026, 12, 10), 10)


SCOPE_AS_OF = date(2001, 6, 1)  # no other ready version exists on this date


def _seed_law(db_session, law_name: str, vector: list[float], articles: int = 12) -> None:
    """One ready statute in force during 2001 whose chunks all share the given vector."""
    model_version = _model_version()
    source = Source(
        name=f"scope-{law_name}", base_url="https://example.test", created_at=datetime.now(UTC)
    )
    document = LegalDocument(source=source, law_id=f"scope-{law_name}", law_name_kr=law_name)
    version = DocumentVersion(
        document=document,
        mst=f"scope-{law_name}",
        promulgated_date=date(2001, 1, 1),
        effective_date=date(2001, 1, 1),
        end_date=date(2002, 1, 1),
        source_url="https://example.test/scope",
        raw_source_hash="a" * 64,
        norm_source_hash="b" * 64,
        fetched_at=datetime.now(UTC),
        index_state="ready",
    )
    db_session.add(version)
    db_session.flush()
    for index in range(articles):
        provision = Provision(
            version_id=version.id, article_no=str(index + 1), text=f"{law_name} {index}"
        )
        db_session.add(provision)
        db_session.flush()
        chunk = Chunk(
            provision_id=provision.id, version_id=version.id, text=provision.text, token_count=5
        )
        embedding = Embedding(
            model_version=model_version, dim=1024, vector=vector, created_at=datetime.now(UTC)
        )
        db_session.add_all([chunk, embedding])
        db_session.flush()
        db_session.add(
            ChunkEmbedding(
                chunk_id=chunk.id,
                embedding_id=embedding.id,
                model_version=model_version,
                active=True,
                created_at=datetime.now(UTC),
            )
        )
    db_session.flush()


def _seed_scope_corpus(db_session) -> list[float]:
    """Look-alike statutes sit closer to the query than the statute the question names."""
    query = [1.0] + [0.0] * 1023
    farther = [0.8, 0.6] + [0.0] * 1022
    _seed_law(db_session, "근로기준법", farther)
    _seed_law(db_session, "근로기준법 시행령", farther, articles=3)
    _seed_law(db_session, "근로자퇴직급여 보장법", query)
    _seed_law(db_session, "남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률", query)
    return query


def _laws(outcome) -> set[str]:
    return {item.law_name for item in outcome.results}


@pytest.mark.db
def test_unscoped_search_lets_closer_statutes_crowd_out_the_named_one(db_session) -> None:
    # The q022 regression in miniature: nothing of 근로기준법 reaches the top 10.
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(query, SCOPE_AS_OF, 10)

    assert "근로기준법" not in _laws(outcome)
    assert outcome.law_scope == ()


@pytest.mark.db
def test_scope_of_an_act_searches_it_with_its_decree_and_nothing_else(db_session) -> None:
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(
        query, SCOPE_AS_OF, 20, law_names=["근로기준법", "근로기준법 시행령", "근로기준법 시행규칙"]
    )

    assert _laws(outcome) == {"근로기준법", "근로기준법 시행령"}
    assert len(outcome.results) == 15
    # The rule is not indexed, so it is not part of the applied scope.
    assert outcome.law_scope == ("근로기준법", "근로기준법 시행령")


@pytest.mark.db
def test_scope_of_a_decree_excludes_its_act(db_session) -> None:
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(query, SCOPE_AS_OF, 10, law_names=["근로기준법 시행령"])

    assert _laws(outcome) == {"근로기준법 시행령"}
    assert len(outcome.results) == 3


@pytest.mark.db
def test_scope_of_several_statutes_is_their_union(db_session) -> None:
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(
        query, SCOPE_AS_OF, 30, law_names=["근로기준법 시행령", "근로자퇴직급여 보장법"]
    )

    assert _laws(outcome) == {"근로기준법 시행령", "근로자퇴직급여 보장법"}


@pytest.mark.db
def test_scope_matches_stored_names_regardless_of_spacing_and_middle_dots(db_session) -> None:
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(
        query, SCOPE_AS_OF, 10, law_names=["남녀고용평등과 일·가정 양립지원에 관한 법률"]
    )

    assert _laws(outcome) == {"남녀고용평등과 일ㆍ가정 양립 지원에 관한 법률"}


@pytest.mark.db
def test_scope_with_no_searchable_statute_falls_back_to_the_whole_index(db_session) -> None:
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    scoped = retriever.search(query, SCOPE_AS_OF, 10, law_names=["고용보험법"])
    unscoped = retriever.search(query, SCOPE_AS_OF, 10)

    assert [item.chunk_id for item in scoped.results] == [
        item.chunk_id for item in unscoped.results
    ]
    assert scoped.status == "ok"
    assert scoped.law_scope == ()


@pytest.mark.db
def test_empty_or_missing_scope_keeps_the_previous_behaviour(db_session) -> None:
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    baseline = [item.chunk_id for item in retriever.search(query, SCOPE_AS_OF, 10).results]

    for law_names in (None, []):
        outcome = retriever.search(query, SCOPE_AS_OF, 10, law_names=law_names)
        assert [item.chunk_id for item in outcome.results] == baseline


@pytest.mark.db
def test_scope_whose_statute_has_nothing_searchable_falls_back(db_session) -> None:
    # The named statute has a ready version but no chunk: the limited search finds nothing.
    query = _seed_scope_corpus(db_session)
    _seed_law(db_session, "최저임금법", query, articles=0)
    retriever = Retriever(db_session, Settings(), _model_version())

    scoped = retriever.search(query, SCOPE_AS_OF, 10, law_names=["최저임금법"])
    unscoped = retriever.search(query, SCOPE_AS_OF, 10)

    assert scoped.results
    assert [item.chunk_id for item in scoped.results] == [
        item.chunk_id for item in unscoped.results
    ]
    assert scoped.law_scope == ()


@pytest.mark.db
def test_scoped_hits_below_the_threshold_do_not_fall_back(db_session) -> None:
    # 근로기준법 chunks sit at similarity 0.8, the look-alike statutes at 1.0. With the
    # threshold between them the scoped search must report below_threshold rather than
    # answer from the other statutes.
    query = _seed_scope_corpus(db_session)
    retriever = Retriever(db_session, Settings(similarity_threshold=0.9), _model_version())

    scoped = retriever.search(query, SCOPE_AS_OF, 10, law_names=["근로기준법"])
    unscoped = retriever.search(query, SCOPE_AS_OF, 10)

    assert scoped.results == []
    assert scoped.status == "below_threshold"
    assert scoped.law_scope == ("근로기준법",)
    # The same threshold lets the closer statutes through when nothing limits the search.
    assert unscoped.status == "ok" and "근로기준법" not in _laws(unscoped)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("제64조를 위반한 자", {"64"}),
        ("제51조의2를 위반한 자", {"51-2"}),
        ("제64조제1항, 제51조의2제2항", {"64", "51-2"}),
        ("제53조제1항ㆍ제2항, 같은 조 제4항 본문ㆍ제7항", {"53"}),
        ("제60조제1항ㆍ제2항ㆍ제4항 및 제5항", {"60"}),
        # A paragraph range stays inside its article.
        ("제74조제1항부터 제5항까지", {"74"}),
        # An article range includes the numbers that are not written out.
        ("제78조부터 제80조까지, 제82조", {"78", "79", "80", "82"}),
        ("제109조부터 제111조까지", {"109", "110", "111"}),
        # A range with a branch-numbered end point is unsupported: nothing is collected.
        ("제78조의2부터 제80조까지, 제82조", {"82"}),
        ("제78조부터 제80조의2까지", set()),
        # Numbers that belong to another statute are not references of this one.
        ("「민법」 제767조에 따른 친족이 제76조의2를 위반", {"76-2"}),
        ("「민법」제767조", set()),
        ("법 제116조제1항에 따른 과태료", set()),
        ("영 제7조 및 규칙 제3조", set()),
        ("시행령 제7조, 시행규칙 제3조", set()),
        ("같은 법 제9조를 위반", set()),
        # The other statute's list and range stay the other statute's.
        ("법 제39조 및 제42조를 위반한 자", set()),
        ("법 제39조제1항ㆍ제2항, 제42조 또는 제43조", set()),
        ("법 제78조부터 제80조까지", set()),
        ("「민법」 제5조부터 제7조까지의 규정", set()),
        # ... but only up to the end of that list.
        ("법 제39조를 위반한 자와 제64조를 위반한 자", {"64"}),
        # After another statute's range the next reference is this statute's again.
        ("「민법」 제5조부터 제7조까지, 제64조", {"64"}),
        ("법 제78조부터 제80조까지 및 제82조", {"82"}),
        ("제9999조부터 제1조까지", set()),
        ("제1조부터 제9999조까지", set()),
        # A range expands to at most 200 articles.
        ("제1조부터 제201조까지", set()),
        ("위반한 자는 벌금에 처한다", set()),
    ],
)
def test_referenced_articles(text: str, expected: set[str]) -> None:
    assert referenced_articles(text) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("벌칙", True),
        ("과태료", True),
        ("과태료의 부과기준", True),
        # Joint liability says who else is punished, not what the sanction is.
        ("양벌규정", False),
        ("최저 연령과 취직인허증", False),
        ("", False),
        (None, False),
    ],
)
def test_is_sanction_title(title: str | None, expected: bool) -> None:
    assert is_sanction_title(title) is expected


SANCTION_AS_OF = date(2003, 6, 1)
SANCTION_LAW = "제재 시험법"


# These fixtures live on their own pair of axes. Rolled-back test rows stay in the HNSW index
# as dead entries until autovacuum, and the other fixtures of this file all sit on axis 0:
# sharing it let their dead entries crowd these results out of the index scan (seen as an
# intermittent failure after many runs, gone after autovacuum).
_AXIS = 500
SANCTION_QUERY = [0.0] * _AXIS + [1.0] + [0.0] * (1023 - _AXIS)


def _unit(first: float) -> list[float]:
    """A unit vector whose cosine similarity to SANCTION_QUERY is `first`."""
    vector = [0.0] * 1024
    vector[_AXIS], vector[_AXIS + 1] = first, (1 - first * first) ** 0.5
    return vector


def _seed_sanction_law(
    db_session, law_name: str, provisions: list[tuple[str, str | None, str | None, str, float]]
) -> None:
    """A ready statute in force during 2003.

    provisions: (article_no, paragraph_no, title, text, similarity to the query vector).
    """
    model_version = _model_version()
    source = Source(
        name=f"sanction-{law_name}", base_url="https://example.test", created_at=datetime.now(UTC)
    )
    document = LegalDocument(source=source, law_id=f"sanction-{law_name}", law_name_kr=law_name)
    version = DocumentVersion(
        document=document,
        mst=f"sanction-{law_name}",
        promulgated_date=date(2003, 1, 1),
        effective_date=date(2003, 1, 1),
        end_date=date(2004, 1, 1),
        source_url="https://example.test/sanction",
        raw_source_hash="a" * 64,
        norm_source_hash="b" * 64,
        fetched_at=datetime.now(UTC),
        index_state="ready",
    )
    db_session.add(version)
    db_session.flush()
    for article_no, paragraph_no, title, body, similarity in provisions:
        provision = Provision(
            version_id=version.id,
            article_no=article_no,
            paragraph_no=paragraph_no,
            title=title,
            text=body,
        )
        db_session.add(provision)
        db_session.flush()
        chunk = Chunk(provision_id=provision.id, version_id=version.id, text=body, token_count=5)
        embedding = Embedding(
            model_version=model_version,
            dim=1024,
            vector=_unit(similarity),
            created_at=datetime.now(UTC),
        )
        db_session.add_all([chunk, embedding])
        db_session.flush()
        db_session.add(
            ChunkEmbedding(
                chunk_id=chunk.id,
                embedding_id=embedding.id,
                model_version=model_version,
                active=True,
                created_at=datetime.now(UTC),
            )
        )
    db_session.flush()


def _seed_sanction_corpus(db_session) -> list[float]:
    """Conduct articles near the query; the articles that punish them far from it."""
    _seed_sanction_law(
        db_session,
        SANCTION_LAW,
        [
            ("64", None, "최저 연령", "15세 미만인 사람은 근로자로 사용하지 못한다.", 1.0),
            ("79", None, "휴업보상", "요양 중에 있는 근로자에게 휴업보상을 하여야 한다.", 0.9),
            ("70", None, "준용", "제64조를 준용한다.", 0.5),
            ("109", None, "벌칙", "제36조를 위반한 자는 3년 이하의 징역에 처한다.", 0.0),
            (
                "110",
                None,
                "벌칙",
                "제10조, 제64조제1항, 제78조부터 제80조까지를 위반한 자는 징역에 처한다.",
                0.0,
            ),
            ("111", None, "벌칙", "「민법」 제64조에 따른 명령을 위반한 자는 벌금에 처한다.", 0.0),
            ("115", None, "양벌규정", "제109조, 제110조의 위반행위를 하면 법인도 벌한다.", 0.0),
            ("116", "①", "과태료", "제10조를 위반한 자에게는 과태료를 부과한다.", 0.0),
            (
                "116",
                "②",
                "과태료",
                "제79조를 위반한 자에게는 500만원 이하의 과태료를 부과한다.",
                0.0,
            ),
        ],
    )
    # Another statute punishes its own article 64. It must never be attached to the first.
    _seed_sanction_law(
        db_session,
        "제재 다른법",
        [
            ("64", None, "신고", "사업주는 신고하여야 한다.", 0.1),
            ("90", None, "벌칙", "제64조를 위반한 자는 벌금에 처한다.", 0.0),
        ],
    )
    return SANCTION_QUERY


def _articles(outcome) -> list[tuple[str, str | None, str]]:
    return [(item.article_no, item.paragraph_no, item.origin) for item in outcome.results]


@pytest.mark.db
def test_cross_article_appends_the_penalty_articles_that_refer_to_the_results(db_session) -> None:
    query = _seed_sanction_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(query, SANCTION_AS_OF, 2, cross_article=True)

    # Dense order first. Then, by the rank of the article referred to: 110 names 64 with a
    # paragraph and 79 through a range; 116 names 79 in its second paragraph.
    assert _articles(outcome) == [
        ("64", None, "dense"),
        ("79", None, "dense"),
        ("110", None, "cross_article"),
        ("116", "②", "cross_article"),
    ]
    penalty, fine = outcome.results[2:]
    assert penalty.similarity is None and penalty.distance is None
    assert penalty.referenced_from == (SANCTION_LAW, "64")
    assert fine.referenced_from == (SANCTION_LAW, "79")
    assert {item.law_name for item in outcome.results} == {SANCTION_LAW}
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (2, 0)
    assert all(item.referenced_from is None for item in outcome.results[:2])


def test_article_range_expands_to_exactly_the_cap() -> None:
    assert len(referenced_articles("제1조부터 제200조까지")) == 200


@pytest.mark.db
@pytest.mark.parametrize(
    "settings",
    [
        None,
        Settings(cross_article_evidence_enabled=False),
        # Zero articles means off for a direct call too: nothing added, nothing dropped.
        Settings(cross_article_max_articles=0),
    ],
)
def test_cross_article_is_off_unless_requested_and_enabled(db_session, settings) -> None:
    query = _seed_sanction_corpus(db_session)
    requested = settings is not None
    retriever = Retriever(db_session, settings or Settings(), _model_version())

    outcome = retriever.search(query, SANCTION_AS_OF, 2, cross_article=requested)

    assert _articles(outcome) == [("64", None, "dense"), ("79", None, "dense")]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (0, 0)


@pytest.mark.db
def test_cross_article_leaves_the_dense_results_untouched(db_session) -> None:
    query = _seed_sanction_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    plain = retriever.search(query, SANCTION_AS_OF, 3)
    expanded = retriever.search(query, SANCTION_AS_OF, 3, cross_article=True)

    assert expanded.results[: len(plain.results)] == plain.results
    # Article 70 refers to 64 but states no sanction; 111 names article 64 of another act.
    assert [item.article_no for item in expanded.results[3:]] == ["110", "116"]


@pytest.mark.db
def test_cross_article_follows_only_the_results_that_can_seed_the_context(db_session) -> None:
    query = _seed_sanction_corpus(db_session)
    retriever = Retriever(db_session, Settings(context_seed_chunks=1), _model_version())

    # Article 79 is retrieved (rank 2) but is outside the single seed, so the fine that
    # refers to it is neither added nor counted as dropped.
    outcome = retriever.search(query, SANCTION_AS_OF, 2, cross_article=True)

    assert [item.article_no for item in outcome.results] == ["64", "79", "110"]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (1, 0)


def _seed_suppression_law(db_session) -> list[float]:
    """Conduct article 64, a penalty article that ranks right below it, and the penalty
    article and joint-liability rule that refer to article 64 by number."""
    _seed_sanction_law(
        db_session,
        "제재 억제법",
        [
            ("64", None, "최저 연령", "15세 미만인 사람은 근로자로 사용하지 못한다.", 1.0),
            ("107", None, "벌칙", "제36조를 위반한 자는 5년 이하의 징역에 처한다.", 0.9),
            ("110", None, "벌칙", "제64조를 위반한 자는 2년 이하의 징역에 처한다.", 0.0),
            ("115", None, "양벌규정", "제64조의 위반행위를 하면 법인도 벌한다.", 0.0),
        ],
    )
    return SANCTION_QUERY


@pytest.mark.db
def test_cross_article_adds_nothing_when_a_seed_is_already_a_penalty_article(db_session) -> None:
    query = _seed_suppression_law(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    # Article 107 is a dense result among the seeds, so article 110 is not attached even
    # though it refers to the top result. Nothing counts as dropped either.
    outcome = retriever.search(query, SANCTION_AS_OF, 2, cross_article=True)

    assert _articles(outcome) == [("64", None, "dense"), ("107", None, "dense")]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (0, 0)
    assert outcome.cross_article_suppressed is True

    # Not requested at all is a different state from suppressed.
    assert retriever.search(query, SANCTION_AS_OF, 2).cross_article_suppressed is False


@pytest.mark.db
def test_penalty_article_outside_the_seeds_does_not_suppress(db_session) -> None:
    query = _seed_suppression_law(db_session)
    retriever = Retriever(db_session, Settings(context_seed_chunks=1), _model_version())

    # With one seed, article 107 is retrieved but is not a seed: article 64 is followed.
    outcome = retriever.search(query, SANCTION_AS_OF, 2, cross_article=True)

    assert _articles(outcome) == [
        ("64", None, "dense"),
        ("107", None, "dense"),
        ("110", None, "cross_article"),
    ]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (1, 0)
    assert outcome.cross_article_suppressed is False


@pytest.mark.db
def test_seed_without_any_referring_penalty_article_is_not_reported_as_suppressed(
    db_session,
) -> None:
    _seed_sanction_law(
        db_session,
        "제재 없는법",
        [
            # No title at all, and an article nothing refers to.
            ("1", None, None, "이 법은 근로조건의 기준을 정한다.", 1.0),
            ("2", None, "정의", "근로자란 임금을 목적으로 근로를 제공하는 사람을 말한다.", 0.9),
            ("90", None, "벌칙", "제50조를 위반한 자는 벌금에 처한다.", 0.0),
        ],
    )
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(SANCTION_QUERY, SANCTION_AS_OF, 2, cross_article=True)

    assert _articles(outcome) == [("1", None, "dense"), ("2", None, "dense")]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (0, 0)
    assert outcome.cross_article_suppressed is False


@pytest.mark.db
def test_penalty_seed_of_one_statute_suppresses_the_lookup_for_every_statute(db_session) -> None:
    # Two statutes share the seeds: one contributes a conduct article with a penalty
    # article that refers to it, the other a penalty article. The rule is per question.
    _seed_sanction_law(
        db_session,
        "제재 갑법",
        [
            ("64", None, "최저 연령", "15세 미만인 사람은 근로자로 사용하지 못한다.", 1.0),
            ("110", None, "벌칙", "제64조를 위반한 자는 2년 이하의 징역에 처한다.", 0.0),
        ],
    )
    _seed_sanction_law(
        db_session,
        "제재 을법",
        [("28", None, "벌칙", "제6조를 위반한 자는 3년 이하의 징역에 처한다.", 0.9)],
    )
    query = SANCTION_QUERY

    both = Retriever(db_session, Settings(), _model_version()).search(
        query, SANCTION_AS_OF, 2, cross_article=True
    )
    assert [(item.law_name, item.article_no) for item in both.results] == [
        ("제재 갑법", "64"),
        ("제재 을법", "28"),
    ]
    assert both.cross_article_suppressed is True and both.cross_article_added == 0

    # Limited to the first statute (and to its top result, so that article 110 is not
    # itself retrieved), its penalty article is attached as before.
    scoped = Retriever(db_session, Settings(), _model_version()).search(
        query, SANCTION_AS_OF, 1, law_names=["제재 갑법"], cross_article=True
    )
    assert [item.article_no for item in scoped.results if item.origin != "dense"] == ["110"]
    assert scoped.cross_article_suppressed is False


def _suppression(db_session, mode: str, **settings: object):
    retriever = Retriever(
        db_session, Settings(cross_article_suppression=mode, **settings), _model_version()
    )
    return retriever.search(SANCTION_QUERY, SANCTION_AS_OF, 2, cross_article=True)


@pytest.mark.db
@pytest.mark.parametrize(
    ("mode", "added", "suppressed"),
    [("current", [], True), ("narrow", ["110"], False), ("none", ["110"], False)],
)
def test_penalty_seed_for_other_conduct_suppresses_only_under_the_current_rule(
    db_session, mode: str, added: list[str], suppressed: bool
) -> None:
    # Seeds: conduct article 64 and penalty article 107, which punishes article 36 (not a
    # seed). Article 110 punishes article 64.
    _seed_suppression_law(db_session)

    outcome = _suppression(db_session, mode)

    assert [item.article_no for item in outcome.results if item.origin != "dense"] == added
    assert outcome.cross_article_suppressed is suppressed


@pytest.mark.db
@pytest.mark.parametrize(
    ("mode", "added", "suppressed"),
    [("current", [], True), ("narrow", [], True), ("none", ["110"], False)],
)
def test_penalty_seed_that_refers_to_another_seed_suppresses_under_the_narrow_rule(
    db_session, mode: str, added: list[str], suppressed: bool
) -> None:
    # Penalty article 107 is a seed and punishes the other seed, article 64: the question
    # is answered from the seeds. Article 110 also refers to article 64.
    _seed_sanction_law(
        db_session,
        "제재 좁은법",
        [
            ("64", None, "최저 연령", "15세 미만인 사람은 근로자로 사용하지 못한다.", 1.0),
            ("107", "①", "벌칙", "제36조를 위반한 자는 5년 이하의 징역에 처한다.", 0.9),
            ("107", "②", "벌칙", "제64조를 위반한 자는 벌금에 처한다.", 0.0),
            ("110", None, "벌칙", "제64조를 위반한 자는 2년 이하의 징역에 처한다.", 0.0),
        ],
    )

    # The reference sits in paragraph 2, which is not the retrieved chunk: the article is
    # read as a whole.
    outcome = _suppression(db_session, mode)

    assert [item.article_no for item in outcome.results if item.origin != "dense"] == added
    assert outcome.cross_article_suppressed is suppressed


@pytest.mark.db
def test_narrow_rule_ignores_self_reference_and_references_between_penalty_seeds(
    db_session,
) -> None:
    # Both seeds are penalty articles. 107 refers to itself and to 109; neither is a
    # conduct seed, so nothing suppresses. 115 (joint liability) is never attached.
    _seed_sanction_law(
        db_session,
        "제재 자기참조법",
        [
            ("107", None, "벌칙", "제107조 및 제109조의 죄는 가중한다.", 1.0),
            ("109", None, "벌칙", "제36조를 위반한 자는 징역에 처한다.", 0.9),
            ("112", None, "벌칙", "제109조의 미수범은 처벌한다.", 0.0),
            ("115", None, "양벌규정", "제107조의 위반행위를 하면 법인도 벌한다.", 0.0),
        ],
    )

    outcome = _suppression(db_session, "narrow")

    assert outcome.cross_article_suppressed is False
    # As without suppression, a penalty seed is itself followed.
    assert [item.article_no for item in outcome.results if item.origin != "dense"] == ["112"]


@pytest.mark.db
def test_narrow_rule_does_not_match_article_numbers_across_statutes(db_session) -> None:
    # The penalty seed of one statute refers to "제64조"; the conduct seed numbered 64
    # belongs to another statute. That is not a reference to it.
    _seed_sanction_law(
        db_session,
        "제재 갑법",
        [
            ("64", None, "최저 연령", "15세 미만인 사람은 근로자로 사용하지 못한다.", 1.0),
            ("110", None, "벌칙", "제64조를 위반한 자는 2년 이하의 징역에 처한다.", 0.0),
        ],
    )
    _seed_sanction_law(
        db_session,
        "제재 을법",
        [("28", None, "벌칙", "제64조를 위반한 자는 3년 이하의 징역에 처한다.", 0.9)],
    )

    current = _suppression(db_session, "current")
    narrow = _suppression(db_session, "narrow")

    assert current.cross_article_suppressed is True and current.cross_article_added == 0
    assert narrow.cross_article_suppressed is False
    assert [(item.law_name, item.article_no) for item in narrow.results[2:]] == [
        ("제재 갑법", "110")
    ]


@pytest.mark.db
def test_narrow_rule_looks_only_at_the_seeds(db_session) -> None:
    # With one seed, penalty article 107 is retrieved but is not a seed under any rule.
    _seed_suppression_law(db_session)

    for mode in ("current", "narrow", "none"):
        outcome = _suppression(db_session, mode, context_seed_chunks=1)
        assert outcome.cross_article_suppressed is False
        assert [item.article_no for item in outcome.results[2:]] == ["110"]


@pytest.mark.db
def test_variants_can_be_computed_from_one_dense_result(db_session) -> None:
    _seed_suppression_law(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())
    dense = retriever.search(SANCTION_QUERY, SANCTION_AS_OF, 2).results

    by_mode = {
        mode: retriever.sanction_chunks(dense, mode) for mode in ("current", "narrow", "none")
    }

    assert by_mode["current"] == ([], 0, True)
    assert [item.article_no for item in by_mode["narrow"][0]] == ["110"]
    assert by_mode["narrow"][0] == by_mode["none"][0]
    assert retriever.sanction_chunks(dense, "per_seed") == by_mode["none"]
    with pytest.raises(ValueError, match="cross_article_suppression"):
        retriever.sanction_chunks(dense, "wide")


def _seed_mixed_conduct_law(db_session) -> None:
    """Seeds: the conduct asked about (8), other conduct (76) and the fine for that other
    conduct (116). The penalty articles for 8 and one more for 76 are far from the query."""
    _seed_sanction_law(
        db_session,
        "제재 혼합법",
        [
            ("8", None, "폭행의 금지", "사용자는 근로자를 폭행하지 못한다.", 1.0),
            ("76", None, "괴롭힘의 금지", "직장 내 괴롭힘을 하여서는 아니 된다.", 0.9),
            ("116", None, "과태료", "제76조를 위반한 자에게는 과태료를 부과한다.", 0.8),
            ("107", None, "벌칙", "제8조를 위반한 자는 5년 이하의 징역에 처한다.", 0.0),
            ("109", None, "벌칙", "제76조를 위반한 자는 3년 이하의 징역에 처한다.", 0.0),
        ],
    )


@pytest.mark.db
@pytest.mark.parametrize(
    ("mode", "added", "suppressed"),
    [
        ("current", [], True),
        ("narrow", [], True),
        ("none", ["107", "109"], False),
        ("per_seed", ["107"], False),
    ],
)
def test_per_seed_rule_follows_the_seed_that_no_penalty_seed_refers_to(
    db_session, mode: str, added: list[str], suppressed: bool
) -> None:
    _seed_mixed_conduct_law(db_session)
    retriever = Retriever(db_session, Settings(cross_article_suppression=mode), _model_version())

    outcome = retriever.search(SANCTION_QUERY, SANCTION_AS_OF, 3, cross_article=True)

    assert [item.article_no for item in outcome.results if item.origin != "dense"] == added
    assert outcome.cross_article_suppressed is suppressed
    if mode == "per_seed":
        assert outcome.results[-1].referenced_from == ("제재 혼합법", "8")


@pytest.mark.db
def test_per_seed_rule_is_suppressed_only_when_no_conduct_seed_is_left(db_session) -> None:
    # 107 refers to the only conduct seed (in a paragraph that is not the retrieved chunk).
    _seed_sanction_law(
        db_session,
        "제재 좁은법",
        [
            ("64", None, "최저 연령", "15세 미만인 사람은 근로자로 사용하지 못한다.", 1.0),
            ("107", "①", "벌칙", "제36조를 위반한 자는 5년 이하의 징역에 처한다.", 0.9),
            ("107", "②", "벌칙", "제64조를 위반한 자는 벌금에 처한다.", 0.0),
            ("110", None, "벌칙", "제64조를 위반한 자는 2년 이하의 징역에 처한다.", 0.0),
        ],
    )

    outcome = _suppression(db_session, "per_seed")

    assert outcome.cross_article_suppressed is True and outcome.cross_article_added == 0


@pytest.mark.db
def test_per_seed_rule_follows_a_seed_next_to_a_penalty_seed_for_other_conduct(
    db_session,
) -> None:
    # 107 punishes article 36, which is not a seed: article 64 is still followed.
    _seed_suppression_law(db_session)

    outcome = _suppression(db_session, "per_seed")

    assert [item.article_no for item in outcome.results[2:]] == ["110"]
    assert outcome.cross_article_suppressed is False


@pytest.mark.db
def test_per_seed_rule_does_not_follow_penalty_seeds(db_session) -> None:
    # Both seeds are penalty articles. Without suppression 112 is attached through 109;
    # per seed nothing is followed, and that is not reported as suppressed.
    _seed_sanction_law(
        db_session,
        "제재 자기참조법",
        [
            ("107", None, "벌칙", "제107조 및 제109조의 죄는 가중한다.", 1.0),
            ("109", None, "벌칙", "제36조를 위반한 자는 징역에 처한다.", 0.9),
            ("112", None, "벌칙", "제109조의 미수범은 처벌한다.", 0.0),
        ],
    )

    outcome = _suppression(db_session, "per_seed")

    assert (outcome.cross_article_added, outcome.cross_article_suppressed) == (0, False)


@pytest.mark.db
def test_per_seed_rule_can_attach_what_the_cap_cut_without_suppression(db_session) -> None:
    # Without suppression the two penalty articles of the first seed fill the cap and 203
    # is cut. Per seed the first seed is skipped (penalty seed 200 refers to it), so 203 is
    # attached: a candidate of "none", not one of the articles "none" attached.
    _seed_sanction_law(
        db_session,
        "제재 상한법",
        [
            ("10", None, "보장", "공민권 행사를 보장하여야 한다.", 1.0),
            ("20", None, "신고", "사업주는 신고하여야 한다.", 0.9),
            ("200", None, "벌칙", "제10조를 위반한 자는 징역에 처한다.", 0.8),
            ("201", None, "벌칙", "제10조를 위반한 자는 벌금에 처한다.", 0.0),
            ("202", None, "과태료", "제10조를 위반한 자에게는 과태료를 부과한다.", 0.0),
            ("203", None, "과태료", "제20조를 위반한 자에게는 과태료를 부과한다.", 0.0),
        ],
    )
    retriever = Retriever(db_session, Settings(), _model_version())
    dense = retriever.search(SANCTION_QUERY, SANCTION_AS_OF, 3).results

    unsuppressed, dropped, _ = retriever.sanction_chunks(dense, "none")
    per_seed, per_seed_dropped, suppressed = retriever.sanction_chunks(dense, "per_seed")

    assert ([item.article_no for item in unsuppressed], dropped) == (["201", "202"], 1)
    assert ([item.article_no for item in per_seed], per_seed_dropped) == (["203"], 0)
    assert suppressed is False


def test_suppression_setting_defaults_to_the_current_rule_and_rejects_other_values() -> None:
    assert Settings().cross_article_suppression == "current"
    with pytest.raises(ValidationError):
        Settings(cross_article_suppression="wide")


@pytest.mark.db
def test_several_chunks_of_one_seed_article_count_as_one_source(db_session) -> None:
    _seed_sanction_law(
        db_session,
        "제재 다항법",
        [
            ("64", "①", "최저 연령", "15세 미만인 사람은 근로자로 사용하지 못한다.", 1.0),
            ("64", "②", "최저 연령", "취직인허증은 본인의 신청에 따라 발급한다.", 0.95),
            ("64", "③", "최저 연령", "고용노동부장관은 인허를 취소하여야 한다.", 0.9),
            ("110", None, "벌칙", "제64조제1항을 위반한 자는 2년 이하의 징역에 처한다.", 0.0),
        ],
    )
    retriever = Retriever(db_session, Settings(), _model_version())

    outcome = retriever.search(SANCTION_QUERY, SANCTION_AS_OF, 3, cross_article=True)

    # Three paragraphs of article 64 are seeds; article 110 is attached exactly once.
    assert [(item.article_no, item.origin) for item in outcome.results] == [
        ("64", "dense"),
        ("64", "dense"),
        ("64", "dense"),
        ("110", "cross_article"),
    ]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (1, 0)


@pytest.mark.db
def test_cross_article_never_adds_a_joint_liability_article(db_session) -> None:
    query = _seed_suppression_law(db_session)
    settings = Settings(cross_article_max_articles=5)
    retriever = Retriever(db_session, settings, _model_version())

    # Only article 64 is retrieved. Articles 110 and 115 both refer to it; the joint
    # liability rule (115) is not a sanction article and is neither added nor dropped.
    outcome = retriever.search(query, SANCTION_AS_OF, 1, cross_article=True)

    assert [item.article_no for item in outcome.results] == ["64", "110"]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (1, 0)


@pytest.mark.db
def test_cross_article_cap_counts_what_it_leaves_out(db_session) -> None:
    query = _seed_sanction_corpus(db_session)
    retriever = Retriever(db_session, Settings(cross_article_max_articles=1), _model_version())

    outcome = retriever.search(query, SANCTION_AS_OF, 2, cross_article=True)

    assert [item.article_no for item in outcome.results] == ["64", "79", "110"]
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (1, 1)


@pytest.mark.db
def test_cross_article_skips_articles_already_retrieved(db_session) -> None:
    query = _seed_sanction_corpus(db_session)
    retriever = Retriever(db_session, Settings(cross_article_max_articles=5), _model_version())

    # k covers the whole statute, so every penalty article is already a dense result. The
    # only article left to add would be one that is not there yet: none.
    outcome = retriever.search(query, SANCTION_AS_OF, 50, cross_article=True)

    assert all(item.origin == "dense" for item in outcome.results)
    assert len({item.chunk_id for item in outcome.results}) == len(outcome.results)
    assert (outcome.cross_article_added, outcome.cross_article_dropped) == (0, 0)


@pytest.mark.db
def test_cross_article_follows_only_results_that_passed_the_threshold(db_session) -> None:
    query = _seed_sanction_corpus(db_session)

    # Article 79 (similarity 0.9) is filtered out, so the fine that refers to it is not added.
    kept = Retriever(db_session, Settings(similarity_threshold=0.95), _model_version()).search(
        query, SANCTION_AS_OF, 2, cross_article=True
    )
    assert [item.article_no for item in kept.results] == ["64", "110"]
    assert kept.status == "ok"

    # Nothing passes (this query is orthogonal to every chunk): no added chunk stands in
    # for the filtered results.
    strict = Retriever(db_session, Settings(similarity_threshold=0.5), _model_version())
    below = strict.search([0.0, 0.0, 1.0] + [0.0] * 1021, SANCTION_AS_OF, 2, cross_article=True)
    assert below.results == [] and below.status == "below_threshold"
    assert below.cross_article_added == 0


@pytest.mark.db
def test_cross_article_stays_inside_the_statute_version_of_the_result(db_session) -> None:
    query = _seed_sanction_corpus(db_session)
    retriever = Retriever(db_session, Settings(), _model_version())

    # Limited to the other statute: its article 64 is followed to its own penalty article,
    # never to article 110 of the first statute.
    outcome = retriever.search(
        query, SANCTION_AS_OF, 1, law_names=["제재 다른법"], cross_article=True
    )

    assert [(item.law_name, item.article_no, item.origin) for item in outcome.results] == [
        ("제재 다른법", "64", "dense"),
        ("제재 다른법", "90", "cross_article"),
    ]
    assert outcome.law_scope == ("제재 다른법",)


def _added(chunk_id: int, article_no: str, tokens: int = 1) -> RetrievedChunk:
    return dataclasses.replace(
        _chunk(1, article_no, tokens),
        chunk_id=chunk_id,
        distance=None,
        similarity=None,
        origin="cross_article",
        referenced_from=("테스트법", "1"),
    )


def test_packer_adds_reference_chunks_after_the_seeds_without_displacing_any() -> None:
    dense = [_paragraph(index, str(index), None) for index in range(1, 8)]
    results = [*dense, _added(100, "110"), _added(101, "116")]
    packer = ContextPacker(_packer_settings(seed=5, max_chunks=8), _OneTokenCounter())

    packed = packer.pack(results)

    assert [item.chunk_id for item in packed] == [1, 2, 3, 4, 5, 100, 101]


def test_packer_never_uses_a_reference_chunk_as_a_seed() -> None:
    results = [_paragraph(1, "1", None), _added(100, "110"), _added(101, "116")]
    packer = ContextPacker(_packer_settings(seed=1, max_chunks=2), _OneTokenCounter())

    # One seed slot and one more chunk: the dense result keeps the seed, one reference fits.
    assert [item.chunk_id for item in packer.pack(results)] == [1, 100]


def test_packer_drops_a_reference_chunk_that_does_not_fit_the_budget() -> None:
    long_text = " ".join(["벌칙"] * 500)
    results = [
        _paragraph(1, "1", None),
        dataclasses.replace(_added(100, "110"), text=long_text),
        _added(101, "116"),
    ]
    # Budget is 400 - 2 - 4 = 394 words: the 500-word chunk is left out, the next one fits.
    packer = ContextPacker(_packer_settings(), _WordCounter())

    assert [item.chunk_id for item in packer.pack(results)] == [1, 101]


def test_packer_keeps_siblings_working_next_to_reference_chunks() -> None:
    results = [
        _paragraph(1, "26", "①"),
        _paragraph(2, "27", None),
        _paragraph(3, "26", "②"),
        _added(100, "110"),
    ]
    packer = ContextPacker(_packer_settings(seed=2, max_chunks=4), _OneTokenCounter())

    # Seeds 1 and 2, then the reference chunk, then the sibling paragraph of article 26.
    # The final order is rank order, where reference chunks come after every dense result.
    assert [item.chunk_id for item in packer.pack(results)] == [1, 2, 3, 100]


class _OneTokenCounter:
    def count(self, value: str) -> int:
        return 1


class _WordCounter:
    def count(self, value: str) -> int:
        return len(value.split())
