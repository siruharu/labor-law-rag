import dataclasses
from datetime import UTC, date, datetime

import pytest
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
