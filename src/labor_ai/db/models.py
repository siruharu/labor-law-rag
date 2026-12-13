from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "source"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    license: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    legal_documents: Mapped[list[LegalDocument]] = relationship(back_populates="source")


class LegalDocument(Base):
    __tablename__ = "legal_document"
    __table_args__ = (UniqueConstraint("source_id", "law_id", name="uq_legal_document_source_law"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id"), nullable=False)
    law_id: Mapped[str] = mapped_column(Text, nullable=False)
    law_name_kr: Mapped[str] = mapped_column(Text, nullable=False)
    department: Mapped[str | None] = mapped_column(Text)

    source: Mapped[Source] = relationship(back_populates="legal_documents")
    versions: Mapped[list[DocumentVersion]] = relationship(back_populates="document")


class DocumentVersion(Base):
    __tablename__ = "document_version"
    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "effective_date",
            name="uq_document_version_effective_date",
        ),
        UniqueConstraint(
            "document_id",
            "effective_date",
            "raw_source_hash",
            name="uq_document_version_raw_hash",
        ),
        CheckConstraint(
            "effective_date >= promulgated_date",
            name="ck_version_effective_after_promulgated",
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date > effective_date",
            name="ck_version_end_after_effective",
        ),
        CheckConstraint(
            "index_state IN ('pending', 'parsing', 'chunking', 'embedding', 'ready', 'failed')",
            name="ck_version_index_state",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("legal_document.id"), nullable=False)
    mst: Mapped[str] = mapped_column(Text, nullable=False)
    promulgated_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    raw_source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    norm_source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    index_state: Mapped[str] = mapped_column(Text, nullable=False, default="pending")

    document: Mapped[LegalDocument] = relationship(back_populates="versions")
    provisions: Mapped[list[Provision]] = relationship(back_populates="version")
    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="version",
        primaryjoin="DocumentVersion.id == foreign(Chunk.version_id)",
    )


class Provision(Base):
    __tablename__ = "provision"
    __table_args__ = (
        UniqueConstraint("id", "version_id", name="uq_provision_id_version"),
        UniqueConstraint(
            "version_id",
            "article_no",
            "paragraph_no",
            name="uq_provision_location",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("document_version.id"), nullable=False)
    article_no: Mapped[str] = mapped_column(Text, nullable=False)
    paragraph_no: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    version: Mapped[DocumentVersion] = relationship(back_populates="provisions")
    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="provision",
        overlaps="chunks,version",
    )


class Chunk(Base):
    __tablename__ = "chunk"
    __table_args__ = (
        ForeignKeyConstraint(
            ["provision_id", "version_id"],
            ["provision.id", "provision.version_id"],
            name="fk_chunk_provision_version",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    provision_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    version_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)

    provision: Mapped[Provision] = relationship(
        back_populates="chunks",
        overlaps="chunks,version",
    )
    version: Mapped[DocumentVersion] = relationship(
        back_populates="chunks",
        primaryjoin="foreign(Chunk.version_id) == DocumentVersion.id",
        overlaps="chunks,provision",
    )
    embeddings: Mapped[list[ChunkEmbedding]] = relationship(back_populates="chunk")


class Embedding(Base):
    __tablename__ = "embedding"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    model_version: Mapped[str] = mapped_column(Text, nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[list[float]] = mapped_column(Vector(1024), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    links: Mapped[list[ChunkEmbedding]] = relationship(back_populates="embedding")


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embedding"
    __table_args__ = (
        UniqueConstraint("chunk_id", "model_version", name="pk_chunk_embedding_model"),
        Index("one_active_per_chunk", "chunk_id", unique=True, postgresql_where="active"),
    )

    chunk_id: Mapped[int] = mapped_column(ForeignKey("chunk.id"), primary_key=True)
    embedding_id: Mapped[int] = mapped_column(ForeignKey("embedding.id"), nullable=False)
    model_version: Mapped[str] = mapped_column(Text, primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    chunk: Mapped[Chunk] = relationship(back_populates="embeddings")
    embedding: Mapped[Embedding] = relationship(back_populates="links")


class IngestionJob(Base):
    __tablename__ = "ingestion_job"
    __table_args__ = (
        CheckConstraint("kind IN ('raw_ingest', 'index_build', 'reindex')", name="ck_job_kind"),
        CheckConstraint(
            "status IN ('pending', 'running', 'done', 'failed', 'retrying', 'orphaned')",
            name="ck_job_status",
        ),
        CheckConstraint(
            "step IN ('fetch', 'parse', 'upsert_doc', 'chunk', 'embed', 'activate')",
            name="ck_job_step",
        ),
        Index(
            "uq_ingestion_job_active_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where="status IN ('pending', 'running', 'retrying')",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    step: Mapped[str] = mapped_column(Text, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)


class AnswerAudit(Base):
    __tablename__ = "answer_audit"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    request_id: Mapped[str] = mapped_column(Text, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    llm_model_version: Mapped[str] = mapped_column(Text, nullable=False)
    embedder_model_version: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_hash: Mapped[str] = mapped_column(Text, nullable=False)
    citation_verifier_version: Mapped[str] = mapped_column(Text, nullable=False)
    retrieval_params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    retrieved_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    citations_resolved: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    grounding_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # LLM calls started for this request: 0 none, 1 first answer, 2 one regeneration.
    # NULL on rows written before migration 0004 (not recorded).
    generation_attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # One entry per generation that failed citation verification: attempt, raw_answer
    # (capped), grounding_ok, citation_verifier_version, checks. Internal diagnosis only;
    # citations_resolved stays the record of the final verification. NULL on rows written
    # before migration 0005.
    failed_generations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    external_llm_used: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
