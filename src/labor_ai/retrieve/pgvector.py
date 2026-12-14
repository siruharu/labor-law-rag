from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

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


def _squash_name(value: str) -> str:
    """Statute names compare equal regardless of spacing and middle dots."""
    return re.sub(r"[\s·ㆍ・]+", "", value)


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
    # Statute names the search was actually limited to, as stored. Not the requested scope:
    # empty when no limit was asked for or when the limit was dropped (see Retriever.search).
    law_scope: tuple[str, ...] = ()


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
            self.settings.llm_system_prompt_reserve if system_tokens is None else system_tokens
        )
        budget = (
            self.settings.llm_num_ctx
            - system_budget
            - self.settings.llm_max_output_tokens
            - question_tokens
        )
        costs: dict[int, int] = {}
        ranked: list[RetrievedChunk] = []
        for result in results:
            if result.chunk_id not in costs:
                costs[result.chunk_id] = self.token_counter.count(self.formatter(result))
                ranked.append(result)

        # context_seed_chunks picks by rank; context_max_chunks caps the final context.
        seed_limit = min(self.settings.context_seed_chunks, self.settings.context_max_chunks)
        packed: list[RetrievedChunk] = []
        used = 0
        for result in ranked:
            if len(packed) >= seed_limit:
                break
            if used + costs[result.chunk_id] > budget:
                continue
            packed.append(result)
            used += costs[result.chunk_id]

        # Keep the paragraphs of one article together. The chunk that answers the question
        # can rank just below the cut while a sibling paragraph of the same article made it
        # in (e.g. the paragraph with the penalty vs. the one on prosecution). Siblings found
        # in the retrieved set are added after the ranked picks, up to context_max_chunks
        # and the token budget. Nothing is evicted for them: swapping a higher-ranked chunk
        # out for a lower-ranked sibling was measured to drop the gold article of another
        # question (docs/evaluation/mvp_baseline_2026-12-12.md section 4-2).
        rank = {item.chunk_id: index for index, item in enumerate(ranked)}
        articles = {self._article(item) for item in packed}
        for candidate in ranked:
            if len(packed) >= self.settings.context_max_chunks:
                break
            cost = costs[candidate.chunk_id]
            if (
                candidate in packed
                or self._article(candidate) not in articles
                or used + cost > budget
            ):
                continue
            packed.append(candidate)
            used += cost

        # Rank order is kept: the ranked picks first, then the added siblings. Regrouping the
        # paragraphs by article made the model refuse an answerable question more often
        # (docs/evaluation/mvp_baseline_2026-12-12.md section 4-2).
        return sorted(packed, key=lambda item: rank[item.chunk_id])

    @staticmethod
    def _article(chunk: RetrievedChunk) -> tuple[int, str]:
        return (chunk.version_id, chunk.article_no)


class Retriever:
    def __init__(self, session: Session, settings: Settings, active_model_version: str) -> None:
        self.session = session
        self.settings = settings
        self.active_model_version = active_model_version

    def search(
        self,
        vector: list[float],
        as_of: date,
        k: int,
        law_names: Sequence[str] | None = None,
    ) -> RetrievalOutcome:
        """Return the k nearest chunks in force on as_of.

        law_names limits the search to those statutes. The limit is dropped, and the whole
        index searched, when none of them is searchable on as_of or the limited search
        finds nothing: a scope must never turn an answerable question into a refusal.
        """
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

        scope = self._searchable_names(as_of, law_names) if law_names else []
        rows = self._nearest(vector, as_of, k, scope)
        if scope and not rows:
            scope = []
            rows = self._nearest(vector, as_of, k, scope)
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
        return RetrievalOutcome(results, status, eligible_versions, tuple(scope))

    def _searchable_names(self, as_of: date, law_names: Sequence[str]) -> list[str]:
        """Stored names of the requested statutes that have a ready version on as_of."""
        wanted = {_squash_name(name) for name in law_names}
        stored = self.session.scalars(
            select(LegalDocument.law_name_kr)
            .join(DocumentVersion, DocumentVersion.document_id == LegalDocument.id)
            .where(
                DocumentVersion.effective_date <= as_of,
                (DocumentVersion.end_date.is_(None) | (DocumentVersion.end_date > as_of)),
                DocumentVersion.index_state == "ready",
            )
            .distinct()
        ).all()
        return sorted(name for name in stored if _squash_name(name) in wanted)

    def _nearest(
        self, vector: list[float], as_of: date, k: int, scope: Sequence[str]
    ) -> Sequence[Any]:
        distance = Embedding.vector.cosine_distance(vector).label("distance")
        conditions = [
            ChunkEmbedding.active.is_(True),
            ChunkEmbedding.model_version == self.active_model_version,
            DocumentVersion.effective_date <= as_of,
            (DocumentVersion.end_date.is_(None) | (DocumentVersion.end_date > as_of)),
            DocumentVersion.index_state == "ready",
        ]
        if scope:
            conditions.append(LegalDocument.law_name_kr.in_(scope))
        return self.session.execute(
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
            .where(*conditions)
            .order_by(distance)
            .limit(k)
        ).all()
