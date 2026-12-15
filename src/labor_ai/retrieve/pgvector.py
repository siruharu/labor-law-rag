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


DENSE = "dense"
CROSS_ARTICLE = "cross_article"
CROSS_ARTICLE_REASON = "referenced_by_penalty_article"

# Titles of the articles that state a sanction. 양벌규정 is left out on purpose: it says who
# else is punished, not what the sanction for the conduct is (measured to add an unrelated
# citation, docs/evaluation/phase10_cross_article_evidence_2026-12-14.md section 3).
_SANCTION_TITLE = re.compile(r"벌칙|과태료")
# "제64조", "제51조의2"; a paragraph may follow ("제64조제1항") and is ignored.
_ARTICLE_REF = re.compile(r"제(\d+)조(?:의(\d+))?")
# What may stand between two references of one list: "제53조제1항ㆍ제2항, 같은 조 제4항 본문".
_LIST_GAP = re.compile(
    r"(?:\s|,|ㆍ|·|및|또는|부터|까지|본문|단서|같은\s*조|각\s*호|제\d+항|제\d+호)*"
)
_RANGE_GAP = re.compile(r"부터\s*")
# A number written right after one of these belongs to another statute: "「민법」 제767조",
# and in a decree or rule "법 제116조", "영 제7조", "시행령 제7조", "시행규칙 제3조".
_FOREIGN_PREFIX = ("」", "법", "영", "령", "칙")
# Most articles one range may expand to, against a malformed "제1조부터 제9999조까지".
_MAX_RANGE = 200


def referenced_articles(text: str) -> set[str]:
    """Article numbers of the same statute that text refers to, as stored ("64", "51-2").

    Paragraph numbers are ignored: a reference to 제64조제1항 is a reference to article 64.
    "제78조부터 제80조까지" also yields 79. A range with a branch-numbered end point
    ("제78조의2부터 ...") is not supported and contributes nothing, not even its end points.
    A reference to another statute is skipped together with the references listed after
    it ("법 제39조 및 제42조") or the range it opens ("「민법」 제5조부터 제7조까지"); what
    follows such a range is read as this statute's again. A range longer than _MAX_RANGE
    articles contributes nothing.
    """
    found: set[str] = set()
    matches = list(_ARTICLE_REF.finditer(text))
    foreign_until = -1  # end offset of the last reference known to be another statute's
    index = 0
    while index < len(matches):
        match = matches[index]
        gap_start = matches[index - 1].end() if index else 0
        between = text[gap_start : match.start()]
        foreign = between.rstrip().endswith(_FOREIGN_PREFIX) or (
            foreign_until == gap_start and bool(_LIST_GAP.fullmatch(between))
        )
        following = matches[index + 1] if index + 1 < len(matches) else None
        is_range = (
            following is not None
            and bool(_RANGE_GAP.fullmatch(text[match.end() : following.start()]))
            and text[following.end() :].startswith("까지")
        )
        last = following if is_range and following is not None else match
        if foreign:
            # A list after a single foreign reference stays foreign ("법 제39조 및 제42조").
            # After a foreign range the next reference is read as this statute's again.
            foreign_until = -1 if is_range else last.end()
        elif is_range and following is not None:
            first_no, last_no = int(match.group(1)), int(following.group(1))
            plain = not match.group(2) and not following.group(2)
            if plain and first_no <= last_no and last_no - first_no < _MAX_RANGE:
                found.update(str(number) for number in range(first_no, last_no + 1))
        else:
            found.add(match.group(1) + (f"-{match.group(2)}" if match.group(2) else ""))
        index += 2 if is_range else 1
    return found


def is_sanction_title(title: str | None) -> bool:
    return bool(title and _SANCTION_TITLE.search(title))


def _article_order(article_no: str) -> tuple[int, int]:
    head, _, branch = article_no.partition("-")
    return (int(head) if head.isdigit() else 0, int(branch) if branch.isdigit() else 0)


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
    # None for a chunk that was not found by vector search (origin other than "dense").
    distance: float | None
    similarity: float | None
    origin: str = DENSE
    # For a cross_article chunk: the retrieved article that this article refers to.
    referenced_from: tuple[str, str] | None = None


@dataclass(frozen=True)
class RetrievalOutcome:
    results: list[RetrievedChunk]
    status: str
    eligible_versions: int
    # Statute names the search was actually limited to, as stored. Not the requested scope:
    # empty when no limit was asked for or when the limit was dropped (see Retriever.search).
    law_scope: tuple[str, ...] = ()
    # Penalty articles appended after the dense results, and candidates left out by the cap.
    cross_article_added: int = 0
    cross_article_dropped: int = 0
    # True when penalty articles were asked for but none were attached because of a context
    # seed that was already a penalty article (which seeds count depends on
    # cross_article_suppression). Distinguishes that case from "none refers to it".
    cross_article_suppressed: bool = False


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
            if result.origin != DENSE or used + costs[result.chunk_id] > budget:
                continue
            packed.append(result)
            used += costs[result.chunk_id]

        # Chunks added by reference follow the ranked picks and never displace one. They
        # take what is left of context_max_chunks and the token budget, before siblings.
        for result in ranked:
            if len(packed) >= self.settings.context_max_chunks:
                break
            if result.origin == DENSE or used + costs[result.chunk_id] > budget:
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
        cross_article: bool = False,
    ) -> RetrievalOutcome:
        """Return the k nearest chunks in force on as_of.

        law_names limits the search to those statutes. The limit is dropped, and the whole
        index searched, when none of them is searchable on as_of or the limited search
        finds nothing: a scope must never turn an answerable question into a refusal.

        cross_article appends, after the k dense results, the penalty articles of the same
        statute versions that refer to a retrieved article by number (see sanction_chunks).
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
        threshold = self.settings.similarity_threshold
        if threshold is not None:
            results = [
                item
                for item in results
                if item.similarity is not None and item.similarity >= threshold
            ]
            status = "ok" if results else "below_threshold"
        else:
            status = "ok"
        # Only what passed the threshold is expanded: an added chunk carries no similarity
        # of its own and must not stand in for a dense result that was filtered out.
        added: list[RetrievedChunk] = []
        dropped = 0
        suppressed = False
        if (
            cross_article
            and results
            and self.settings.cross_article_evidence_enabled
            and self.settings.cross_article_max_articles > 0
        ):
            added, dropped, suppressed = self.sanction_chunks(results)
        return RetrievalOutcome(
            [*results, *added],
            status,
            eligible_versions,
            tuple(scope),
            len(added),
            dropped,
            suppressed,
        )

    def sanction_chunks(
        self, dense: Sequence[RetrievedChunk], suppression: str | None = None
    ) -> tuple[list[RetrievedChunk], int, bool]:
        """Penalty articles that refer to a dense result's article, how many the cap cut,
        and whether the lookup was suppressed.

        A candidate is a provision of the same document version whose title names a
        sanction and whose text refers to the retrieved article number. One chunk is added
        per penalty article: the first chunk of the first such provision. Candidates are
        ordered by the rank of the dense result they come from, then by article number,
        and capped at cross_article_max_articles. Only the first context_seed_chunks dense
        results (the seeds) are followed.

        suppression (default: settings.cross_article_suppression) decides what a penalty
        article among the seeds does:
        - "current": nothing is added.
        - "narrow": nothing is added when that penalty article refers to another seed of
          the same version that is not a penalty article. Otherwise it is a penalty for
          some other conduct and the seeds are followed as usual.
        - "none": the seeds are always followed.
        - "per_seed": decided seed by seed. A seed that a penalty seed refers to is not
          followed (its penalty article is already a seed), and neither is a penalty seed.
          The remaining seeds are followed. Suppressed only when that leaves none of the
          seeds that are not penalty articles.
        """
        mode = suppression or self.settings.cross_article_suppression
        if mode not in ("current", "narrow", "none", "per_seed"):
            raise ValueError(f"unknown cross_article_suppression: {mode}")
        limit = self.settings.cross_article_max_articles
        # Only the articles that can become context seeds are followed. A penalty article
        # reached from a low-ranked result is mostly unrelated to the question.
        sources: list[tuple[int, str]] = []
        for item in dense[: self.settings.context_seed_chunks]:
            key = (item.version_id, item.article_no)
            if key not in sources:
                sources.append(key)
        version_ids = sorted({version_id for version_id, _ in sources})
        provisions = self.session.execute(
            select(
                Provision.id,
                Provision.version_id,
                Provision.article_no,
                Provision.title,
                Provision.text,
            )
            .where(Provision.version_id.in_(version_ids), Provision.title.is_not(None))
            .order_by(Provision.id)
        ).all()
        # (version_id, referenced article) -> penalty articles -> first referring provision
        referring: dict[tuple[int, str], dict[str, int]] = {}
        # (version_id, penalty article) -> articles it refers to. An article can be stored
        # as several provisions (one per paragraph); they are read as one article.
        penalties: dict[tuple[int, str], set[str]] = {}
        for provision_id, version_id, article_no, title, text in provisions:
            if not is_sanction_title(title):
                continue
            targets = penalties.setdefault((version_id, article_no), set())
            for target in referenced_articles(text):
                if target != article_no:
                    targets.add(target)
                    referring.setdefault((version_id, target), {}).setdefault(
                        article_no, provision_id
                    )

        penalty_seeds = [key for key in sources if key in penalties]
        conduct_seeds = {key for key in sources if key not in penalties}
        if mode == "current":
            # Vector search already put a penalty article among the seeds: the question is
            # answered from there. Following the other seeds then mostly attaches penalty
            # articles for different conduct (docs/evaluation/
            # phase10_cross_article_evidence_2026-12-14.md section 6.2), so nothing is added.
            suppressed = bool(penalty_seeds)
        elif mode == "narrow":
            # A penalty seed for unrelated conduct (often another statute's) must not turn
            # the lookup off (docs/evaluation/phase12_test_isolation_2026-12-14.md section 3).
            suppressed = any(
                (version_id, target) in conduct_seeds
                for version_id, article_no in penalty_seeds
                for target in penalties[(version_id, article_no)]
            )
        elif mode == "per_seed":
            # A penalty seed speaks for the seeds it refers to and for nothing else: with
            # the narrow rule one such pair still turned the lookup off for a seed about
            # other conduct (docs/evaluation/phase13_narrow_suppression_2026-12-15.md
            # section 1).
            covered = {
                (version_id, target)
                for version_id, article_no in penalty_seeds
                for target in penalties[(version_id, article_no)]
            }
            sources = [key for key in sources if key in conduct_seeds and key not in covered]
            suppressed = bool(conduct_seeds) and not sources
        else:
            suppressed = False
        if suppressed:
            return [], 0, True

        present = {(item.version_id, item.article_no) for item in dense}
        candidates: list[tuple[int, str]] = []  # referring provision, source article
        seen: set[tuple[int, str]] = set()
        for version_id, source_article in sources:
            found = referring.get((version_id, source_article), {})
            for article_no in sorted(found, key=_article_order):
                key = (version_id, article_no)
                # Already retrieved by vector search, or already found for another source.
                if key in present or key in seen:
                    continue
                seen.add(key)
                candidates.append((found[article_no], source_article))
        if not candidates:
            return [], 0, False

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
                Provision.id.label("provision_id"),
            )
            .join(ChunkEmbedding, ChunkEmbedding.chunk_id == Chunk.id)
            .join(Provision, Provision.id == Chunk.provision_id)
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .join(LegalDocument, LegalDocument.id == DocumentVersion.document_id)
            .where(
                Provision.id.in_([provision_id for provision_id, _ in candidates]),
                ChunkEmbedding.active.is_(True),
                ChunkEmbedding.model_version == self.active_model_version,
            )
            .order_by(Chunk.id)
        ).all()
        first_chunk: dict[int, Any] = {}
        for row in rows:
            first_chunk.setdefault(row._mapping["provision_id"], row)
        dense_chunks = {item.chunk_id for item in dense}
        # A candidate counts only if it has an indexed chunk that is not already a result.
        # `dropped` is then exactly what the cap left out.
        addable = [
            (first_chunk[provision_id], source_article)
            for provision_id, source_article in candidates
            if provision_id in first_chunk and first_chunk[provision_id][0] not in dense_chunks
        ]
        dropped = max(0, len(addable) - limit)
        added = [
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
                distance=None,
                similarity=None,
                origin=CROSS_ARTICLE,
                referenced_from=(row[2], source_article),
            )
            for row, source_article in addable[:limit]
        ]
        return added, dropped, False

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
