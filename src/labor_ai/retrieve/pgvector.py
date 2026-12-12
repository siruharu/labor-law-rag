from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings
from labor_ai.db.models import (
    Chunk,
    ChunkEmbedding,
    DocumentVersion,
    Embedding,
    LegalDocument,
    Provision,
)


class ModelVersionMismatchError(RuntimeError):
    pass


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: int
    version_id: int
    law_name: str
    article_no: str
    paragraph_no: str | None
    effective_date: date
    end_date: date | None
    source_url: str
    text: str
    token_count: int
    distance: float
    similarity: float


@dataclass(frozen=True)
class RetrievalOutcome:
    results: list[RetrievedChunk]
    status: str
    eligible_versions: int


class LlmTokenCounter(Protocol):
    def count(self, text: str) -> int: ...


class ContextPacker:
    def __init__(
        self,
        settings: Settings,
        token_counter: LlmTokenCounter,
        formatter: Callable[[RetrievedChunk], str] | None = None,
    ) -> None:
        self.settings = settings
        self.token_counter = token_counter
        self.formatter = formatter or (lambda item: item.text)

    def pack(
        self,
        results: list[RetrievedChunk],
        question_tokens: int = 0,
        system_tokens: int | None = None,
    ) -> list[RetrievedChunk]:
        system_budget = (
            self.settings.llm_system_prompt_reserve
            if system_tokens is None
            else system_tokens
        )
        budget = (
            self.settings.llm_num_ctx
            - system_budget
            - self.settings.llm_max_output_tokens
            - question_tokens
        )
        packed: list[RetrievedChunk] = []
        used = 0
        seen: set[int] = set()
        for result in results:
            token_count = self.token_counter.count(self.formatter(result))
            if result.chunk_id in seen or used + token_count > budget:
                continue
            packed.append(result)
            seen.add(result.chunk_id)
            used += token_count
            if len(packed) >= self.settings.context_max_chunks:
                break
        return packed


class Retriever:
    def __init__(self, session: Session, settings: Settings, active_model_version: str) -> None:
        self.session = session
        self.settings = settings
        self.active_model_version = active_model_version

    def search(self, vector: list[float], as_of: date, k: int) -> RetrievalOutcome:
        if k < 1:
            raise ValueError("k must be positive")
        all_active_versions = set(
            self.session.scalars(
                select(ChunkEmbedding.model_version).where(ChunkEmbedding.active.is_(True))
            ).all()
        )
        if all_active_versions and all_active_versions != {self.active_model_version}:
            raise ModelVersionMismatchError(
                f"active model versions {sorted(all_active_versions)} do not match "
                f"query model {self.active_model_version}"
            )
        eligible_versions = int(
            self.session.scalar(
                select(func.count(DocumentVersion.id)).where(
                    DocumentVersion.effective_date <= as_of,
                    (DocumentVersion.end_date.is_(None) | (DocumentVersion.end_date > as_of)),
                    DocumentVersion.index_state == "ready",
                )
            )
            or 0
        )
        if not eligible_versions:
            return RetrievalOutcome([], "no_eligible_versions", 0)
        if not all_active_versions:
            return RetrievalOutcome([], "below_threshold", eligible_versions)

        distance = Embedding.vector.cosine_distance(vector).label("distance")
        rows = self.session.execute(
            select(
                Chunk.id,
                DocumentVersion.id,
                LegalDocument.law_name_kr,
                Provision.article_no,
                Provision.paragraph_no,
                DocumentVersion.effective_date,
                DocumentVersion.end_date,
                DocumentVersion.source_url,
                Chunk.text,
                Chunk.token_count,
                distance,
            )
            .join(ChunkEmbedding, ChunkEmbedding.chunk_id == Chunk.id)
            .join(Embedding, Embedding.id == ChunkEmbedding.embedding_id)
            .join(Provision, Provision.id == Chunk.provision_id)
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .join(LegalDocument, LegalDocument.id == DocumentVersion.document_id)
            .where(
                ChunkEmbedding.active.is_(True),
                ChunkEmbedding.model_version == self.active_model_version,
                DocumentVersion.effective_date <= as_of,
                (DocumentVersion.end_date.is_(None) | (DocumentVersion.end_date > as_of)),
                DocumentVersion.index_state == "ready",
            )
            .order_by(distance)
            .limit(k)
        ).all()
        results = [
            RetrievedChunk(
                chunk_id=row[0],
                version_id=row[1],
                law_name=row[2],
                article_no=row[3],
                paragraph_no=row[4],
                effective_date=row[5],
                end_date=row[6],
                source_url=row[7],
                text=row[8],
                token_count=row[9],
                distance=float(row._mapping["distance"]),
                similarity=1 - float(row._mapping["distance"]),
            )
            for row in rows
        ]
        if self.settings.similarity_threshold is not None:
            results = [
                item for item in results if item.similarity >= self.settings.similarity_threshold
            ]
            status = "ok" if results else "below_threshold"
        else:
            status = "ok"
        return RetrievalOutcome(results, status, eligible_versions)
