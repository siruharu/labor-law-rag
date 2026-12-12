from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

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
from labor_ai.embedding.index_service import IndexBuildService
from labor_ai.ingest.chunker import Chunker


class WordTokenizer:
    def count(self, text: str) -> int:
        return len(text.split()) + 2

    def split(self, text: str, max_tokens: int) -> list[str]:
        words = text.split()
        budget = max_tokens - 2
        return [
            " ".join(words[index : index + budget])
            for index in range(0, len(words), budget)
        ]


class FakeEmbedder:
    model_version = "fake-bge-m3@fixture"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> SimpleNamespace:
        self.calls.append(texts)
        return SimpleNamespace(vectors=[[1.0] + [0.0] * 1023 for _ in texts])


class FailingEmbedder(FakeEmbedder):
    model_version = "fake-bge-m3@failure"

    def embed(self, texts: list[str]) -> SimpleNamespace:
        raise RuntimeError("embedding failed")


@pytest.mark.db
def test_index_build_activates_embeddings_and_marks_version_ready(db_session) -> None:
    source = Source(
        name="index-fixture",
        base_url="https://example.test",
        created_at=datetime.now(UTC),
    )
    document = LegalDocument(source=source, law_id="index-fixture", law_name_kr="색인 테스트")
    version = DocumentVersion(
        document=document,
        mst="index-fixture",
        promulgated_date=date(2020, 1, 1),
        effective_date=date(2020, 1, 2),
        source_url="https://example.test/law",
        raw_source_hash="a" * 64,
        norm_source_hash="b" * 64,
        fetched_at=datetime.now(UTC),
    )
    db_session.add(version)
    db_session.flush()
    db_session.add_all(
        [
            Provision(version_id=version.id, article_no="1", title="목적", text="짧은 조문"),
            Provision(version_id=version.id, article_no="2", title="정의", text="긴 조문 " * 20),
        ]
    )
    db_session.flush()
    stale = Chunk(
        provision_id=db_session.scalar(
            select(Provision.id).where(
                Provision.version_id == version.id,
                Provision.article_no == "1",
            )
        ),
        version_id=version.id,
        text="old header chunk",
        token_count=3,
    )
    db_session.add(stale)
    db_session.flush()
    stale_embedding = Embedding(
        model_version="fake-bge-m3@fixture",
        dim=1024,
        vector=[1.0] + [0.0] * 1023,
        created_at=datetime.now(UTC),
    )
    db_session.add(stale_embedding)
    db_session.flush()
    db_session.add(
        ChunkEmbedding(
            chunk_id=stale.id,
            embedding_id=stale_embedding.id,
            model_version="fake-bge-m3@fixture",
            active=True,
            created_at=datetime.now(UTC),
        )
    )
    db_session.flush()
    settings = Settings(embedding_batch_size=1)
    tokenizer = WordTokenizer()
    embedder = FakeEmbedder()
    service = IndexBuildService(
        db_session,
        settings,
        embedder,
        Chunker(settings, tokenizer),
    )

    job = service.build(version.id)

    assert job.status == "done"
    assert db_session.get(DocumentVersion, version.id).index_state == "ready"
    assert db_session.scalar(select(func.count(Chunk.id)).where(Chunk.version_id == version.id)) > 0
    active = db_session.scalars(
        select(ChunkEmbedding)
        .join(Chunk)
        .where(Chunk.version_id == version.id, ChunkEmbedding.active.is_(True))
    ).all()
    assert len(active) > 0
    assert all(item.model_version == "fake-bge-m3@fixture" for item in active)
    assert len(embedder.calls) == 2
    assert db_session.get(Chunk, stale.id) is None

    embedding_count = db_session.scalar(select(func.count(Embedding.id)))
    second = service.build(version.id)

    assert second.status == "done"
    assert db_session.scalar(select(func.count(Embedding.id))) == embedding_count
    assert db_session.get(DocumentVersion, version.id).index_state == "ready"


@pytest.mark.db
def test_failed_reindex_keeps_ready_state(db_session) -> None:
    source = Source(
        name="failure-fixture",
        base_url="https://example.test",
        created_at=datetime.now(UTC),
    )
    document = LegalDocument(source=source, law_id="failure-fixture", law_name_kr="실패 테스트")
    version = DocumentVersion(
        document=document,
        mst="failure-fixture",
        promulgated_date=date(2020, 1, 1),
        effective_date=date(2020, 1, 2),
        source_url="https://example.test/law",
        raw_source_hash="c" * 64,
        norm_source_hash="d" * 64,
        fetched_at=datetime.now(UTC),
    )
    db_session.add(version)
    db_session.flush()
    db_session.add(Provision(version_id=version.id, article_no="43-2", text="조문"))
    db_session.flush()
    settings = Settings()
    first = IndexBuildService(
        db_session,
        settings,
        FakeEmbedder(),
        Chunker(settings, WordTokenizer()),
    )
    first.build(version.id)

    failing = IndexBuildService(
        db_session,
        settings,
        FailingEmbedder(),
        Chunker(settings, WordTokenizer()),
    )
    with pytest.raises(RuntimeError, match="embedding failed"):
        failing.build(version.id)

    assert db_session.get(DocumentVersion, version.id).index_state == "ready"
