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
        Retriever(db_session, Settings(), "wrong-model").search(
            vector, date(2026, 12, 10), 10
        )
