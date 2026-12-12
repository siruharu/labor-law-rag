from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings
from labor_ai.db.models import (
    Chunk,
    ChunkEmbedding,
    DocumentVersion,
    Embedding,
    IngestionJob,
    Provision,
)
from labor_ai.embedding.ollama_bge_m3 import (
    OllamaBgeM3Embedder,
    model_version_from_settings,
    resolve_ollama_digest,
)
from labor_ai.ingest.chunker import Chunker, TransformersTokenCounter


class IndexBuildService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        embedder: OllamaBgeM3Embedder,
        chunker: Chunker,
    ) -> None:
        self.session = session
        self.settings = settings
        self.embedder = embedder
        self.chunker = chunker

    @classmethod
    def from_settings(cls, session: Session, settings: Settings) -> IndexBuildService:
        tokenizer = get_token_counter(settings.tokenizer_model, settings.tokenizer_revision)
        chunker = Chunker(settings, tokenizer)
        digest = resolve_ollama_digest(settings)
        model_version = model_version_from_settings(
            settings.model_copy(update={"ollama_model_digest": digest}),
            settings.tokenizer_revision,
        )
        return cls(
            session,
            settings,
            OllamaBgeM3Embedder(settings, tokenizer, model_version=model_version),
            chunker,
        )

    def build(self, version_id: int) -> IngestionJob:
        key = hashlib.sha256(f"index_build|{version_id}".encode()).hexdigest()
        existing = self.session.scalar(
            select(IngestionJob).where(
                IngestionJob.idempotency_key == key,
                IngestionJob.status.in_(("pending", "running", "retrying")),
            )
        )
        if existing is not None:
            return existing
        job = IngestionJob(
            kind="index_build",
            target={"version_id": version_id},
            status="pending",
            step="chunk",
            idempotency_key=key,
            updated_at=datetime.now(UTC),
        )
        self.session.add(job)
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            existing = self.session.scalar(
                select(IngestionJob).where(
                    IngestionJob.idempotency_key == key,
                    IngestionJob.status.in_(('pending', 'running', 'retrying')),
                )
            )
            if existing is None:
                raise
            return existing
        now = datetime.now(UTC)
        job.status = "running"
        job.lease_until = now + timedelta(minutes=10)
        job.started_at = now
        self.session.commit()
        previous_index_state: str | None = None
        try:
            version = self.session.get(DocumentVersion, version_id)
            if version is None:
                raise LookupError(f"document version not found: {version_id}")
            previous_index_state = version.index_state
            provisions = list(
                self.session.scalars(
                    select(Provision)
                    .where(Provision.version_id == version_id)
                    .order_by(Provision.id)
                )
            )
            drafts = self.chunker.chunk(provisions)
            chunks: list[Chunk] = []
            for draft in drafts:
                chunk = self.session.scalar(
                    select(Chunk).where(
                        Chunk.provision_id == draft.provision_id,
                        Chunk.text == draft.text,
                    )
                )
                if chunk is None:
                    chunk = Chunk(
                        provision_id=draft.provision_id,
                        version_id=draft.version_id,
                        text=draft.text,
                        token_count=draft.token_count,
                    )
                    self.session.add(chunk)
                    self.session.flush()
                chunks.append(chunk)
            job.step = "embed"
            job.updated_at = datetime.now(UTC)
            self.session.commit()
            missing = [
                chunk for chunk in chunks
                if self.session.scalar(
                    select(ChunkEmbedding).where(
                        ChunkEmbedding.chunk_id == chunk.id,
                        ChunkEmbedding.model_version == self.embedder.model_version,
                    )
                ) is None
            ]
            job.counts = {"chunks": len(chunks), "embedded": 0, "embeddings": 0}
            self.session.commit()
            for offset in range(0, len(missing), self.settings.embedding_batch_size):
                batch_chunks = missing[offset : offset + self.settings.embedding_batch_size]
                batch = self.embedder.embed([chunk.text for chunk in batch_chunks])
                for chunk, vector in zip(batch_chunks, batch.vectors, strict=True):
                    embedding = Embedding(
                        model_version=self.embedder.model_version,
                        dim=len(vector),
                        vector=vector,
                        created_at=datetime.now(UTC),
                    )
                    self.session.add(embedding)
                    self.session.flush()
                    self.session.add(
                        ChunkEmbedding(
                            chunk_id=chunk.id,
                            embedding_id=embedding.id,
                            model_version=self.embedder.model_version,
                            active=False,
                            created_at=datetime.now(UTC),
                        )
                    )
                job.counts = {
                    "chunks": len(chunks),
                    "embedded": min(offset + len(batch_chunks), len(missing)),
                    "embeddings": min(offset + len(batch_chunks), len(missing)),
                }
                job.lease_until = datetime.now(UTC) + timedelta(minutes=10)
                self.session.commit()
            job.step = "activate"
            self.session.flush()
            chunk_ids = [chunk.id for chunk in chunks]
            stale_chunks = list(
                self.session.scalars(
                    select(Chunk).where(
                        Chunk.version_id == version_id,
                        ~Chunk.id.in_(chunk_ids),
                    )
                )
            )
            stale_ids = [chunk.id for chunk in stale_chunks]
            if stale_ids:
                stale_embedding_ids = list(
                    self.session.scalars(
                        select(ChunkEmbedding.embedding_id).where(
                            ChunkEmbedding.chunk_id.in_(stale_ids)
                        )
                    )
                )
                self.session.execute(
                    delete(ChunkEmbedding).where(ChunkEmbedding.chunk_id.in_(stale_ids))
                )
                self.session.execute(delete(Chunk).where(Chunk.id.in_(stale_ids)))
                if stale_embedding_ids:
                    self.session.execute(
                        delete(Embedding).where(Embedding.id.in_(stale_embedding_ids))
                    )
            self.session.execute(
                update(ChunkEmbedding)
                .where(
                    ChunkEmbedding.chunk_id.in_(
                        select(Chunk.id).where(Chunk.version_id == version_id)
                    )
                )
                .values(active=False)
            )
            self.session.execute(
                update(ChunkEmbedding)
                .where(
                    ChunkEmbedding.chunk_id.in_(chunk_ids),
                    ChunkEmbedding.model_version == self.embedder.model_version,
                )
                .values(active=True)
            )
            version.index_state = "ready"
            job.status = "done"
            job.counts = {"chunks": len(chunks), "embeddings": len(missing)}
            job.ended_at = datetime.now(UTC)
            job.updated_at = job.ended_at
            job.lease_until = None
            self.session.commit()
            return job
        except Exception as error:
            self.session.rollback()
            failed = self.session.get(IngestionJob, job.id)
            failed_version = self.session.get(DocumentVersion, version_id)
            if failed_version is not None and previous_index_state != "ready":
                failed_version.index_state = "failed"
            if failed is not None:
                failed.status = "failed"
                failed.error = str(error)
                failed.updated_at = datetime.now(UTC)
                failed.lease_until = None
                self.session.commit()
            raise


@lru_cache(maxsize=2)
def get_token_counter(model_name: str, revision: str) -> TransformersTokenCounter:
    return TransformersTokenCounter(model_name, revision)

