from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from labor_ai.core.config import Settings
from labor_ai.db.models import AnswerAudit
from labor_ai.generate.citation import CitationReport, CitationVerifier
from labor_ai.generate.prompt import REFUSAL_ANSWER, Prompter, is_refusal
from labor_ai.generate.provider import (
    ContextOverflowError,
    LLMProvider,
    LLMUnavailableError,
    Reply,
)
from labor_ai.query.coverage import search_scope
from labor_ai.query.intent import LEGAL_ADVICE_ANSWER, asks_about_sanction
from labor_ai.retrieve.pgvector import (
    CROSS_ARTICLE,
    CROSS_ARTICLE_REASON,
    RetrievalOutcome,
    RetrievedChunk,
    Retriever,
)

logger = logging.getLogger(__name__)

# Upper bound on a rejected raw answer stored in answer_audit.failed_generations.
FAILED_ANSWER_MAX_CHARS = 8000


class QueryState:
    NO_MATCH = "no_match"
    OUT_OF_COVERAGE = "out_of_coverage"
    LAW_NOT_INDEXED = "law_not_indexed"
    INDEX_MODEL_MISMATCH = "index_model_mismatch"
    GROUNDING_FAILED = "grounding_failed"
    LLM_UNAVAILABLE = "llm_unavailable"
    PROVIDER_NOT_ALLOWED = "provider_not_allowed"
    CONTEXT_OVERFLOW = "context_overflow"
    OK = "ok"


@dataclass(frozen=True)
class QueryResponse:
    state: str
    answer: str
    citations: list[dict[str, object]]
    retrieved: list[dict[str, object]]
    grounding_ok: bool
    llm_model_version: str
    embedder_model_version: str
    provider: str
    notice: str
    request_id: str


class QueryService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        retriever: Retriever,
        prompter: Prompter,
        provider: LLMProvider,
        verifier: CitationVerifier | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.retriever = retriever
        self.prompter = prompter
        self.provider = provider
        self.verifier = verifier or CitationVerifier()
        self._attempts = 0
        self._failed_generations: list[dict[str, object]] = []
        self._cross_article = False

    def refuse_legal_advice(
        self,
        question: str,
        as_of: date,
        k: int = 10,
        request_id: str | None = None,
    ) -> QueryResponse:
        """Answer a pre-classified legal-advice request without retrieval or generation."""
        return self._refuse_before_retrieval(
            request_id,
            question,
            as_of,
            QueryState.NO_MATCH,
            LEGAL_ADVICE_ANSWER,
            k,
            {"refusal_reason": "legal_advice_request"},
        )

    def refuse_unindexed_laws(
        self,
        question: str,
        as_of: date,
        laws: list[str],
        k: int = 10,
        request_id: str | None = None,
    ) -> QueryResponse:
        """Refuse a question whose named statutes are not indexed, without any model call."""
        return self._refuse_before_retrieval(
            request_id,
            question,
            as_of,
            QueryState.LAW_NOT_INDEXED,
            f"질문에 명시된 법령({', '.join(laws)})은 수집·색인되지 않아 답변할 수 없습니다.",
            k,
            {"refusal_reason": "law_not_indexed", "unindexed_laws": laws},
        )

    def _refuse_before_retrieval(
        self,
        request_id: str | None,
        question: str,
        as_of: date,
        state: str,
        answer: str,
        k: int,
        audit_params: dict[str, object],
    ) -> QueryResponse:
        self._attempts = 0
        self._failed_generations = []
        self._cross_article = False
        return self._finish(
            request_id or str(uuid4()),
            question,
            as_of,
            state,
            answer,
            RetrievalOutcome([], "not_run", 0),
            [],
            llm_model_version="not_called",
            k=k,
            audit_params=audit_params,
        )

    def run(
        self,
        question: str,
        as_of: date,
        vector: list[float],
        k: int = 10,
        request_id: str | None = None,
    ) -> QueryResponse:
        request_id = request_id or str(uuid4())
        self._attempts = 0
        self._failed_generations = []
        scope = search_scope(question)
        # Decided from the wording alone, before retrieval: no model classifies the intent.
        self._cross_article = (
            self.settings.cross_article_evidence_enabled
            and self.settings.cross_article_max_articles > 0
            and asks_about_sanction(question)
        )
        # Each option is passed only when it applies, so the common path is unchanged.
        options: dict[str, Any] = {}
        if scope:
            options["law_names"] = scope
        if self._cross_article:
            options["cross_article"] = True
        retrieval = self.retriever.search(vector, as_of, k, **options)
        if retrieval.status == "no_eligible_versions":
            return self._finish(
                request_id,
                question,
                as_of,
                QueryState.OUT_OF_COVERAGE,
                "해당 기준일에 시행 중인 수집 법령 버전이 없습니다.",
                retrieval,
                [],
            )
        if not retrieval.results:
            return self._finish(
                request_id,
                question,
                as_of,
                QueryState.NO_MATCH,
                "제공된 자료에서 확인되지 않습니다.",
                retrieval,
                [],
            )
        messages = self.prompter.build(question, retrieval.results)
        if self.prompter.last_packed and retrieval.results[0].chunk_id not in {
            item.chunk_id for item in self.prompter.last_packed
        }:
            logger.warning(
                "top retrieval chunk was excluded from context: chunk_id=%s",
                retrieval.results[0].chunk_id,
            )
        context_results = self.prompter.last_packed
        try:
            reply = self._generate(messages)
            if is_refusal(reply.text):
                return self._refused(request_id, question, as_of, retrieval, reply, k, messages)
            report = self.verifier.verify(reply.text, context_results, as_of)
            if not report.grounding_ok:
                self._record_failed_generation(reply, report)
                messages = self._retry_messages(messages, reply.text)
                reply = self._generate(messages)
                if is_refusal(reply.text):
                    return self._refused(request_id, question, as_of, retrieval, reply, k, messages)
                report = self.verifier.verify(reply.text, context_results, as_of)
                if not report.grounding_ok:
                    self._record_failed_generation(reply, report)
            state = QueryState.OK if report.grounding_ok else QueryState.GROUNDING_FAILED
            answer = (
                reply.text
                if report.grounding_ok
                else "근거를 확인할 수 없어 답변을 제공하지 않습니다."
            )
            return self._finish(
                request_id,
                question,
                as_of,
                state,
                answer,
                retrieval,
                # A rejected answer is returned without citations (ARCHITECTURE 5.1). The
                # audit row keeps what the verifier resolved, for diagnosis only.
                report.citations_resolved if report.grounding_ok else [],
                reply.model_version,
                report.grounding_ok,
                k,
                messages,
                audit_citations=report.citations_resolved,
            )
        except ContextOverflowError:
            return self._finish(
                request_id,
                question,
                as_of,
                QueryState.CONTEXT_OVERFLOW,
                "질문과 근거가 너무 깁니다.",
                retrieval,
                [],
                k=k,
                prompt_messages=messages,
            )
        except LLMUnavailableError:
            return self._finish(
                request_id,
                question,
                as_of,
                QueryState.LLM_UNAVAILABLE,
                "생성 모델을 사용할 수 없습니다.",
                retrieval,
                [],
                k=k,
                prompt_messages=messages,
            )

    @staticmethod
    def _origin_fields(item: RetrievedChunk) -> dict[str, object]:
        """How a chunk came to be retrieved. Added chunks also name the article they follow."""
        origin = getattr(item, "origin", "dense")
        fields: dict[str, object] = {"retrieval_origin": origin}
        if origin == CROSS_ARTICLE and item.referenced_from is not None:
            law_name, article_no = item.referenced_from
            fields["cross_article_from"] = {"law_name": law_name, "article_no": article_no}
            fields["cross_article_reason"] = CROSS_ARTICLE_REASON
        return fields

    def _generate(self, messages: list[dict[str, str]]) -> Reply:
        # Counted before the call so a request that fails mid-generation is still recorded.
        self._attempts += 1
        return self.provider.generate(messages)

    def _record_failed_generation(self, reply: Reply, report: CitationReport) -> None:
        # Kept for diagnosis only. The API never returns a rejected answer, and these are
        # not citations shown to anyone.
        self._failed_generations.append(
            {
                "attempt": self._attempts,
                "raw_answer": reply.text[:FAILED_ANSWER_MAX_CHARS],
                "raw_answer_chars": len(reply.text),
                "truncated": len(reply.text) > FAILED_ANSWER_MAX_CHARS,
                "grounding_ok": report.grounding_ok,
                "citation_verifier_version": self.verifier.version,
                "checks": {
                    "has_content": report.has_content,
                    "chunk_in_set": report.chunk_in_set,
                    "version_asof_ok": report.version_asof_ok,
                    "text_matches": report.text_matches,
                },
            }
        )

    def _refused(
        self,
        request_id: str,
        question: str,
        as_of: date,
        retrieval: RetrievalOutcome,
        reply: Reply,
        k: int,
        messages: list[dict[str, str]],
    ) -> QueryResponse:
        # The model said the context does not answer the question: report no_match with the
        # fixed sentence and no citations, never an "ok" answer decorated with labels.
        return self._finish(
            request_id,
            question,
            as_of,
            QueryState.NO_MATCH,
            REFUSAL_ANSWER,
            retrieval,
            [],
            reply.model_version,
            False,
            k,
            messages,
        )

    def _retry_messages(
        self,
        messages: list[dict[str, str]],
        failed_answer: str,
    ) -> list[dict[str, str]]:
        instruction = {
            "role": "user",
            "content": (
                "이전 답변은 검증에 실패했다. 질문에 대한 답을 완전한 문장으로 쓰고, "
                "각 주장 뒤에 참고 자료 블록 앞에 표시된 숫자 라벨을 [[1]], [[2]] 처럼 "
                "정확히 붙여 다시 답하라. 라벨만 출력하지 말라. "
                "질문에 직접 답하는 데 필요한 규정만 간결하게 설명하고, 관련 없는 조문을 "
                "추가로 인용하지 말라."
            ),
        }
        with_answer = [*messages, {"role": "assistant", "content": failed_answer}, instruction]
        if self.prompter.count_messages(with_answer) <= self.prompter.prompt_budget:
            return with_answer
        # The failed answer does not fit next to the context; retry without quoting it.
        return [*messages, instruction]

    def _finish(
        self,
        request_id: str,
        question: str,
        as_of: date,
        state: str,
        answer: str,
        retrieval: RetrievalOutcome,
        citations: list[dict[str, object]],
        llm_model_version: str = "unavailable",
        grounding_ok: bool = False,
        k: int | None = None,
        prompt_messages: list[dict[str, str]] | None = None,
        audit_citations: list[dict[str, object]] | None = None,
        audit_params: dict[str, object] | None = None,
    ) -> QueryResponse:
        refs = [
            {
                "chunk_id": item.chunk_id,
                "version_id": item.version_id,
                "law_name": item.law_name,
                "article_no": item.article_no,
                "paragraph_no": item.paragraph_no,
                "distance": item.distance,
                "similarity": item.similarity,
                "source_url": item.source_url,
                **self._origin_fields(item),
            }
            for item in retrieval.results
        ]
        audit = AnswerAudit(
            request_id=request_id,
            question=question,
            as_of=as_of,
            provider=getattr(self.provider, "provider", "unknown"),
            llm_model_version=llm_model_version,
            embedder_model_version=self.retriever.active_model_version,
            prompt_hash=hashlib.sha256(
                json.dumps(
                    prompt_messages or [{"role": "user", "content": question}],
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode()
            ).hexdigest(),
            citation_verifier_version=self.verifier.version,
            retrieval_params={
                "k": k if k is not None else len(retrieval.results),
                "similarity_threshold": self.settings.similarity_threshold,
                "state": state,
                "law_scope": list(getattr(retrieval, "law_scope", ())),
                "cross_article_enabled": self.settings.cross_article_evidence_enabled,
                "cross_article_triggered": self._cross_article,
                "cross_article_max": self.settings.cross_article_max_articles,
                "cross_article_added": getattr(retrieval, "cross_article_added", 0),
                "cross_article_dropped_count": getattr(retrieval, "cross_article_dropped", 0),
                "cross_article_suppressed": getattr(retrieval, "cross_article_suppressed", False),
                "cross_article_suppression": self.settings.cross_article_suppression,
                **(audit_params or {}),
            },
            retrieved_refs=refs,
            citations_resolved=citations if audit_citations is None else audit_citations,
            answer=answer,
            grounding_ok=grounding_ok,
            generation_attempts=self._attempts,
            failed_generations=list(self._failed_generations),
            # True only when a prompt actually left for an external provider: requests
            # refused before generation never count, whatever provider was selected.
            external_llm_used=self._attempts > 0 and getattr(self.provider, "external", False),
            created_at=datetime.now(UTC),
        )
        self.session.add(audit)
        self.session.commit()
        retrieved: list[dict[str, object]] = [
            {
                "chunk_id": item.chunk_id,
                "version_id": item.version_id,
                "law_name": item.law_name,
                "article_no": item.article_no,
                "paragraph_no": item.paragraph_no,
                "effective_date": item.effective_date.isoformat(),
                "시행일": item.effective_date.isoformat(),
                "distance": item.distance,
                "similarity": item.similarity,
                "source_url": item.source_url,
                **self._origin_fields(item),
            }
            for item in retrieval.results
        ]
        return QueryResponse(
            state,
            answer,
            citations,
            retrieved,
            grounding_ok,
            llm_model_version,
            self.retriever.active_model_version,
            getattr(self.provider, "provider", "unknown"),
            "본 답변은 법률 자문이 아니며 공식 원문을 확인해야 합니다.",
            request_id,
        )
