from datetime import UTC, date, datetime

import pytest
from sqlalchemy.exc import IntegrityError, ProgrammingError

from labor_ai.db.models import (
    Chunk,
    ChunkEmbedding,
    DocumentVersion,
    Embedding,
    IngestionJob,
    LegalDocument,
    Provision,
    Source,
)

pytestmark = pytest.mark.db


def create_document(session) -> LegalDocument:
    source = Source(name="test", base_url="https://example.test", created_at=datetime.now(UTC))
    document = LegalDocument(
        source=source,
        law_id="law-test",
        law_name_kr="테스트법",
    )
    session.add(document)
    session.flush()
    return document


def create_version(
    session,
    document: LegalDocument,
    *,
    effective_date: date,
    end_date: date | None = None,
) -> DocumentVersion:
    version = DocumentVersion(
        document=document,
        mst="mst-test",
        promulgated_date=date(2020, 1, 1),
        effective_date=effective_date,
        end_date=end_date,
        source_url="https://example.test/law",
        raw_source_hash=(f"{effective_date:%Y%m%d}" * 8)[:64],
        norm_source_hash=(f"{effective_date:%Y%m%d}" * 8)[:64],
        fetched_at=datetime.now(UTC),
    )
    session.add(version)
    session.flush()
    return version


def test_overlapping_document_versions_are_rejected(db_session) -> None:
    document = create_document(db_session)
    create_version(
        db_session,
        document,
        effective_date=date(2020, 1, 1),
        end_date=date(2022, 1, 1),
    )
    db_session.commit()
    with pytest.raises(IntegrityError):
        create_version(
            db_session,
            document,
            effective_date=date(2021, 1, 1),
            end_date=date(2023, 1, 1),
        )


def test_null_paragraph_location_is_unique(db_session) -> None:
    document = create_document(db_session)
    version = create_version(db_session, document, effective_date=date(2020, 1, 1))
    db_session.add(Provision(version_id=version.id, article_no="1", text="조문"))
    db_session.flush()
    db_session.add(Provision(version_id=version.id, article_no="1", text="중복 조문"))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_chunk_version_mismatch_is_rejected_by_composite_fk(db_session) -> None:
    document = create_document(db_session)
    first = create_version(
        db_session,
        document,
        effective_date=date(2020, 1, 1),
        end_date=date(2021, 1, 1),
    )
    db_session.commit()
    second = create_version(db_session, document, effective_date=date(2021, 1, 1))
    provision = Provision(
        version_id=first.id,
        article_no="1",
        text="첫 조문",
    )
    db_session.add(provision)
    db_session.flush()

    db_session.add(
        Chunk(
            provision_id=provision.id,
            version_id=second.id,
            text="잘못 연결된 청크",
            token_count=3,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_only_one_active_embedding_per_chunk(db_session) -> None:
    document = create_document(db_session)
    version = create_version(db_session, document, effective_date=date(2020, 1, 1))
    provision = Provision(version_id=version.id, article_no="1", text="조문")
    db_session.add(provision)
    db_session.flush()
    chunk = Chunk(provision_id=provision.id, version_id=version.id, text="청크", token_count=1)
    db_session.add(chunk)
    db_session.flush()
    first = Embedding(
        model_version="model-a",
        dim=1024,
        vector=[0.0] * 1024,
        created_at=datetime.now(UTC),
    )
    second = Embedding(
        model_version="model-b",
        dim=1024,
        vector=[0.0] * 1024,
        created_at=datetime.now(UTC),
    )
    db_session.add_all([first, second])
    db_session.flush()
    db_session.add_all(
        [
            ChunkEmbedding(
                chunk_id=chunk.id,
                embedding_id=first.id,
                model_version="model-a",
                active=True,
                created_at=datetime.now(UTC),
            ),
            ChunkEmbedding(
                chunk_id=chunk.id,
                embedding_id=second.id,
                model_version="model-b",
                active=True,
                created_at=datetime.now(UTC),
            ),
        ]
    )
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_embedding_model_version_must_match_link(db_session) -> None:
    document = create_document(db_session)
    version = create_version(db_session, document, effective_date=date(2020, 1, 1))
    provision = Provision(version_id=version.id, article_no="1", text="조문")
    db_session.add(provision)
    db_session.flush()
    chunk = Chunk(provision_id=provision.id, version_id=version.id, text="청크", token_count=1)
    embedding = Embedding(
        model_version="model-a",
        dim=1024,
        vector=[0.0] * 1024,
        created_at=datetime.now(UTC),
    )
    db_session.add_all([chunk, embedding])
    db_session.flush()
    db_session.add(
        ChunkEmbedding(
            chunk_id=chunk.id,
            embedding_id=embedding.id,
            model_version="model-b",
            active=False,
            created_at=datetime.now(UTC),
        )
    )
    with pytest.raises(ProgrammingError):
        db_session.flush()


def test_active_ingestion_job_key_is_unique_but_done_can_restart(db_session) -> None:
    first = IngestionJob(
        kind="raw_ingest",
        target={"law_name": "테스트"},
        status="pending",
        step="fetch",
        idempotency_key="same-key",
        updated_at=datetime.now(UTC),
    )
    db_session.add(first)
    db_session.flush()
    db_session.add(
        IngestionJob(
            kind="raw_ingest",
            target={"law_name": "테스트"},
            status="running",
            step="fetch",
            idempotency_key="same-key",
            updated_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()
    db_session.add(
        IngestionJob(
            kind="raw_ingest",
            target={"law_name": "테스트"},
            status="done",
            step="fetch",
            idempotency_key="same-key",
            updated_at=datetime.now(UTC),
        )
    )
    db_session.flush()

