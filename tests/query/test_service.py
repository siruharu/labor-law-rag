import dataclasses
from datetime import date

import pytest
from sqlalchemy import select

from labor_ai.core.config import Settings
from labor_ai.db.models import AnswerAudit
from labor_ai.generate.prompt import REFUSAL_ANSWER, Prompter
from labor_ai.generate.provider import (
    ContextOverflowError,
    LLMUnavailableError,
    Reply,
)
from labor_ai.query.intent import LEGAL_ADVICE_ANSWER
from labor_ai.query.service import QueryService, QueryState
from labor_ai.retrieve.pgvector import RetrievalOutcome, RetrievedChunk


def retrieved() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=1,
        version_id=2,
        law_name="근로기준법",
        article_no="26",
        paragraph_no=None,
        effective_date=date(2026, 1, 1),
        end_date=None,
        source_url="https://example.test",
        text="해고하려면 30일 전에 예고하여야 한다.",
        token_count=10,
        distance=0.1,
        similarity=0.9,
    )


class Counter:
    def count(self, value: str) -> int:
        return len(value.split())


class FakeRetriever:
    active_model_version = "embedder-v1"

    def search(self, vector, as_of, k, law_names=None) -> RetrievalOutcome:
        return RetrievalOutcome([retrieved()], "ok", 1)


class RetryProvider:
    provider = "ollama"
    model_version = "qwen-test"

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.calls += 1
        text = "검증 전 답변" if self.calls == 1 else "30일 예고가 필요합니다 [[1]]"
        return Reply(text, self.model_version, self.provider)


class AlwaysUngroundedProvider(RetryProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.calls += 1
        return Reply("근거 없는 답변", self.model_version, self.provider)


class UnavailableProvider(RetryProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        raise LLMUnavailableError("offline")


class OverflowProvider(RetryProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        raise ContextOverflowError("too large")


@pytest.mark.db
def test_grounding_failure_retries_once_and_audits(db_session) -> None:
    provider = RetryProvider()
    service = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    )

    result = service.run("해고 예고?", date(2026, 2, 1), [1.0] * 1024)

    assert result.state == QueryState.OK
    assert provider.calls == 2
    audit = db_session.scalar(select(AnswerAudit).order_by(AnswerAudit.id.desc()))
    assert audit is not None and audit.grounding_ok is True


@pytest.mark.db
def test_no_match_is_distinct_from_llm_failure(db_session) -> None:
    class NoMatchRetriever(FakeRetriever):
        def search(self, vector, as_of, k, law_names=None) -> RetrievalOutcome:
            return RetrievalOutcome([], "no_eligible_versions", 0)

    class NeverProvider(RetryProvider):
        def generate(self, messages):
            raise AssertionError("provider should not be called")

    result = QueryService(
        db_session,
        Settings(),
        NoMatchRetriever(),
        Prompter(Settings(), Counter()),
        NeverProvider(),
    ).run("질문", date(2020, 1, 1), [1.0] * 1024)

    assert result.state == QueryState.OUT_OF_COVERAGE


@pytest.mark.db
@pytest.mark.parametrize(
    ("provider_type", "expected"),
    [
        (AlwaysUngroundedProvider, QueryState.GROUNDING_FAILED),
        (UnavailableProvider, QueryState.LLM_UNAVAILABLE),
        (OverflowProvider, QueryState.CONTEXT_OVERFLOW),
    ],
)
def test_provider_failure_states_are_distinct(db_session, provider_type, expected) -> None:
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider_type(),
    ).run("질문", date(2026, 2, 1), [1.0] * 1024)

    assert result.state == expected


class RefusingProvider(RetryProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.calls += 1
        return Reply("NO_ANSWER", self.model_version, self.provider)


class RecordingProvider(RetryProvider):
    def __init__(self) -> None:
        super().__init__()
        self.seen: list[list[dict[str, str]]] = []

    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.seen.append(messages)
        return super().generate(messages)


@pytest.mark.db
def test_model_refusal_is_no_match_without_citations_or_retry(db_session) -> None:
    provider = RefusingProvider()
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).run("최저임금은 얼마인가요?", date(2026, 2, 1), [1.0] * 1024)

    assert result.state == QueryState.NO_MATCH
    assert result.answer == REFUSAL_ANSWER
    assert result.citations == []
    assert result.grounding_ok is False
    assert provider.calls == 1
    assert len(result.retrieved) == 1
    audit = db_session.scalar(select(AnswerAudit).order_by(AnswerAudit.id.desc()))
    assert audit is not None and audit.retrieval_params["state"] == QueryState.NO_MATCH


@pytest.mark.db
def test_retry_shows_the_failed_answer_to_the_model(db_session) -> None:
    provider = RecordingProvider()
    QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).run("해고 예고?", date(2026, 2, 1), [1.0] * 1024)

    assert len(provider.seen) == 2
    retry = provider.seen[1]
    assert retry[: len(provider.seen[0])] == provider.seen[0]
    assert retry[-2] == {"role": "assistant", "content": "검증 전 답변"}
    assert retry[-1]["role"] == "user"


@pytest.mark.db
def test_retry_drops_failed_answer_when_it_does_not_fit(db_session) -> None:
    class LongAnswerProvider(RecordingProvider):
        def generate(self, messages: list[dict[str, str]]) -> Reply:
            self.seen.append(messages)
            self.calls += 1
            text = "근거 없는 답변 " * 5000 if self.calls == 1 else "30일 예고 [[1]]"
            return Reply(text, self.model_version, self.provider)

    provider = LongAnswerProvider()
    prompter = Prompter(Settings(), Counter())
    result = QueryService(db_session, Settings(), FakeRetriever(), prompter, provider).run(
        "해고 예고?", date(2026, 2, 1), [1.0] * 1024
    )

    assert result.state == QueryState.OK
    retry = provider.seen[1]
    assert all(item["role"] != "assistant" for item in retry)
    assert prompter.count_messages(retry) <= prompter.prompt_budget


class LabelOnlyThenAnswerProvider(RecordingProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.seen.append(messages)
        self.calls += 1
        text = "[[1]]" if self.calls == 1 else "네, 30일 전에 예고해야 합니다. [[1]]"
        return Reply(text, self.model_version, self.provider)


class AlwaysLabelOnlyProvider(RetryProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.calls += 1
        return Reply("[[1]]", self.model_version, self.provider)


@pytest.mark.db
def test_label_only_answer_is_regenerated(db_session) -> None:
    # Golden-set q005 and q011: a yes/no question answered with nothing but "[[1]]".
    provider = LabelOnlyThenAnswerProvider()
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).run("해고하려면 30일 전에 예고해야 하나요?", date(2026, 2, 1), [1.0] * 1024)

    assert provider.calls == 2
    assert provider.seen[1][-2] == {"role": "assistant", "content": "[[1]]"}
    assert result.state == QueryState.OK
    assert result.answer == "네, 30일 전에 예고해야 합니다. [[1]]"


@pytest.mark.db
def test_label_only_answer_is_never_returned_as_ok(db_session) -> None:
    provider = AlwaysLabelOnlyProvider()
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).run("해고하려면 30일 전에 예고해야 하나요?", date(2026, 2, 1), [1.0] * 1024)

    assert provider.calls == 2
    assert result.state == QueryState.GROUNDING_FAILED
    assert result.grounding_ok is False
    assert "[[1]]" not in result.answer
    audit = db_session.scalar(select(AnswerAudit).order_by(AnswerAudit.id.desc()))
    assert audit is not None and audit.grounding_ok is False
    assert audit.citation_verifier_version == "v2"
    assert [item["chunk_id"] for item in audit.citations_resolved] == [1]


def _last_audit(db_session) -> AnswerAudit:
    audit = db_session.scalar(select(AnswerAudit).order_by(AnswerAudit.id.desc()))
    assert audit is not None
    return audit


@pytest.mark.db
def test_grounding_failed_response_has_no_citations_but_audit_keeps_them(db_session) -> None:
    # The label resolves to a real chunk, yet the answer is rejected. The user-facing
    # citations must be empty; the audit copy is a diagnostic record of what resolved,
    # not a list of citations that were shown to anyone.
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        AlwaysLabelOnlyProvider(),
    ).run("질문", date(2026, 2, 1), [1.0] * 1024)

    assert result.state == QueryState.GROUNDING_FAILED
    assert result.citations == []
    assert result.retrieved
    audit = _last_audit(db_session)
    assert audit.grounding_ok is False
    assert [item["chunk_id"] for item in audit.citations_resolved] == [1]


class EmptyRetriever(FakeRetriever):
    def search(self, vector, as_of, k, law_names=None) -> RetrievalOutcome:
        return RetrievalOutcome([], "below_threshold", 1)


class GroundedProvider(RetryProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.calls += 1
        return Reply("30일 예고가 필요합니다 [[1]]", self.model_version, self.provider)


@pytest.mark.db
@pytest.mark.parametrize(
    ("retriever_type", "provider_type", "expected_state", "expected_attempts"),
    [
        (FakeRetriever, GroundedProvider, QueryState.OK, 1),
        (FakeRetriever, RetryProvider, QueryState.OK, 2),
        (FakeRetriever, AlwaysUngroundedProvider, QueryState.GROUNDING_FAILED, 2),
        (FakeRetriever, RefusingProvider, QueryState.NO_MATCH, 1),
        (FakeRetriever, UnavailableProvider, QueryState.LLM_UNAVAILABLE, 1),
        (EmptyRetriever, GroundedProvider, QueryState.NO_MATCH, 0),
    ],
)
def test_audit_records_generation_attempts(
    db_session, retriever_type, provider_type, expected_state, expected_attempts
) -> None:
    result = QueryService(
        db_session,
        Settings(),
        retriever_type(),
        Prompter(Settings(), Counter()),
        provider_type(),
    ).run("질문", date(2026, 2, 1), [1.0] * 1024)

    assert result.state == expected_state
    assert _last_audit(db_session).generation_attempts == expected_attempts
    # Recorded for operators only; the response contract is unchanged.
    assert not hasattr(result, "generation_attempts")


class LongUngroundedProvider(RetryProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.calls += 1
        return Reply("가" * 9000, self.model_version, self.provider)


@pytest.mark.db
def test_audit_keeps_raw_text_of_failed_generations(db_session) -> None:
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        AlwaysUngroundedProvider(),
    ).run("질문", date(2026, 2, 1), [1.0] * 1024)

    # The caller only ever sees the fixed sentence.
    assert result.state == QueryState.GROUNDING_FAILED
    assert "근거 없는 답변" not in result.answer
    assert not hasattr(result, "failed_generations")
    audit = _last_audit(db_session)
    assert "근거 없는 답변" not in audit.answer
    assert audit.generation_attempts == 2
    assert [entry["attempt"] for entry in audit.failed_generations] == [1, 2]
    for entry in audit.failed_generations:
        assert entry["raw_answer"] == "근거 없는 답변"
        assert entry["grounding_ok"] is False
        assert entry["citation_verifier_version"] == "v2"
        assert entry["truncated"] is False
        assert entry["checks"]["chunk_in_set"] is False


@pytest.mark.db
def test_audit_failed_generation_is_kept_when_retry_succeeds_and_empty_otherwise(
    db_session,
) -> None:
    def run(provider) -> AnswerAudit:
        QueryService(
            db_session, Settings(), FakeRetriever(), Prompter(Settings(), Counter()), provider
        ).run("질문", date(2026, 2, 1), [1.0] * 1024)
        return _last_audit(db_session)

    retried = run(RetryProvider())
    assert retried.grounding_ok is True
    assert [(e["attempt"], e["raw_answer"]) for e in retried.failed_generations] == [
        (1, "검증 전 답변")
    ]
    assert run(GroundedProvider()).failed_generations == []
    # A model refusal is not a verification failure.
    assert run(RefusingProvider()).failed_generations == []


@pytest.mark.db
def test_audit_failed_generation_raw_text_is_capped(db_session) -> None:
    QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        LongUngroundedProvider(),
    ).run("질문", date(2026, 2, 1), [1.0] * 1024)

    entry = _last_audit(db_session).failed_generations[0]
    assert len(entry["raw_answer"]) == 8000
    assert entry["raw_answer_chars"] == 9000
    assert entry["truncated"] is True


class PlaceholderLabelThenAnswerProvider(RecordingProvider):
    def generate(self, messages: list[dict[str, str]]) -> Reply:
        self.seen.append(messages)
        self.calls += 1
        text = (
            "취업규칙에는 근로시간을 적어야 합니다 [[N]]."
            if self.calls == 1
            else "취업규칙에는 근로시간을 적어야 합니다 [[1]]."
        )
        return Reply(text, self.model_version, self.provider)


@pytest.mark.db
def test_placeholder_label_is_not_a_citation_and_is_regenerated(db_session) -> None:
    # Golden-set q015: the model copied the literal "[[N]]" out of the instructions.
    provider = PlaceholderLabelThenAnswerProvider()
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).run("취업규칙에는 어떤 사항을 작성해야 하나요?", date(2026, 2, 1), [1.0] * 1024)

    assert provider.calls == 2
    assert result.state == QueryState.OK
    assert [item["chunk_id"] for item in result.citations] == [1]
    audit = _last_audit(db_session)
    assert audit.generation_attempts == 2
    assert audit.failed_generations is not None
    assert "[[N]]" in audit.failed_generations[0]["raw_answer"]


@pytest.mark.db
def test_no_instruction_shows_a_placeholder_label(db_session) -> None:
    # Neither the system prompt nor the retry instruction may spell the label as "[[N]]".
    provider = RecordingProvider()
    QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).run("해고 예고?", date(2026, 2, 1), [1.0] * 1024)

    assert len(provider.seen) == 2
    for message in provider.seen[1]:
        assert "[[N]]" not in message["content"]
    assert "[[1]], [[2]]" in provider.seen[0][0]["content"]
    assert "[[1]], [[2]]" in provider.seen[1][-1]["content"]


@pytest.mark.db
def test_legal_advice_refusal_maps_to_no_match(db_session) -> None:
    # Golden-set q032: retrieval finds articles, the model must still refuse.
    provider = RefusingProvider()
    result = QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).run(
        "내 회사의 취업규칙이 법에 맞는지 법률 자문을 해 주세요.",
        date(2026, 2, 1),
        [1.0] * 1024,
    )

    assert result.state == QueryState.NO_MATCH
    assert result.citations == []
    assert provider.calls == 1


class ExplodingRetriever(FakeRetriever):
    def search(self, vector, as_of, k, law_names=None) -> RetrievalOutcome:
        raise AssertionError("retrieval must not run for a pre-classified advice request")


@pytest.mark.db
def test_pre_classified_advice_request_skips_retrieval_and_generation(db_session) -> None:
    provider = RefusingProvider()
    result = QueryService(
        db_session,
        Settings(),
        ExplodingRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).refuse_legal_advice(
        "내 회사의 취업규칙이 법에 맞는지 법률 자문을 해 주세요.", date(2026, 2, 1)
    )

    assert result.state == QueryState.NO_MATCH
    assert result.answer == LEGAL_ADVICE_ANSWER
    assert result.citations == []
    assert result.retrieved == []
    assert result.grounding_ok is False
    assert provider.calls == 0
    audit = _last_audit(db_session)
    assert audit.generation_attempts == 0
    assert audit.failed_generations == []
    assert audit.retrieval_params["state"] == QueryState.NO_MATCH
    assert audit.retrieval_params["refusal_reason"] == "legal_advice_request"
    assert audit.retrieved_refs == []


@pytest.mark.db
def test_ordinary_refusal_has_no_refusal_reason(db_session) -> None:
    QueryService(
        db_session,
        Settings(),
        FakeRetriever(),
        Prompter(Settings(), Counter()),
        RefusingProvider(),
    ).run("최저임금은 얼마인가요?", date(2026, 2, 1), [1.0] * 1024)

    assert "refusal_reason" not in _last_audit(db_session).retrieval_params


@pytest.mark.db
def test_unindexed_statute_is_refused_without_retrieval_or_generation(db_session) -> None:
    provider = RefusingProvider()
    result = QueryService(
        db_session,
        Settings(),
        ExplodingRetriever(),
        Prompter(Settings(), Counter()),
        provider,
    ).refuse_unindexed_laws(
        "산업재해보상보험법상 업무상 재해 인정 기준은 무엇인가요?",
        date(2026, 2, 1),
        ["산업재해보상보험법"],
    )

    assert result.state == QueryState.LAW_NOT_INDEXED
    assert "산업재해보상보험법" in result.answer
    assert result.citations == []
    assert result.retrieved == []
    assert result.grounding_ok is False
    assert provider.calls == 0
    audit = _last_audit(db_session)
    assert audit.generation_attempts == 0
    assert audit.retrieval_params["state"] == QueryState.LAW_NOT_INDEXED
    assert audit.retrieval_params["refusal_reason"] == "law_not_indexed"
    assert audit.retrieval_params["unindexed_laws"] == ["산업재해보상보험법"]


class ExternalProvider(GroundedProvider):
    provider = "claude"
    external = True


@pytest.mark.db
def test_audit_marks_external_llm_only_when_a_prompt_was_sent(db_session) -> None:
    def service(retriever) -> QueryService:
        return QueryService(
            db_session, Settings(), retriever, Prompter(Settings(), Counter()), ExternalProvider()
        )

    service(FakeRetriever()).run("해고 예고?", date(2026, 2, 1), [1.0] * 1024)
    sent = _last_audit(db_session)
    assert (sent.provider, sent.external_llm_used) == ("claude", True)

    # Refused before generation: nothing left this machine.
    service(ExplodingRetriever()).refuse_legal_advice("법률 자문을 해 주세요.", date(2026, 2, 1))
    assert _last_audit(db_session).external_llm_used is False
    service(EmptyRetriever()).run("해고 예고?", date(2026, 2, 1), [1.0] * 1024)
    assert _last_audit(db_session).external_llm_used is False


@pytest.mark.db
def test_audit_never_marks_the_local_provider_external(db_session) -> None:
    QueryService(
        db_session, Settings(), FakeRetriever(), Prompter(Settings(), Counter()), GroundedProvider()
    ).run("해고 예고?", date(2026, 2, 1), [1.0] * 1024)

    assert _last_audit(db_session).external_llm_used is False


class RecordingRetriever(FakeRetriever):
    def __init__(self, applied: tuple[str, ...] = ()) -> None:
        self.calls: list[dict[str, object]] = []
        self.applied = applied

    def search(self, vector, as_of, k, **kwargs) -> RetrievalOutcome:
        self.calls.append(kwargs)
        return RetrievalOutcome([retrieved()], "ok", 1, self.applied)


@pytest.mark.db
def test_question_naming_a_statute_limits_retrieval_and_audits_the_scope(db_session) -> None:
    retriever = RecordingRetriever(applied=("근로기준법",))
    service = QueryService(
        db_session, Settings(), retriever, Prompter(Settings(), Counter()), RetryProvider()
    )

    result = service.run("근로기준법상 해고 예고는?", date(2026, 2, 1), [1.0] * 1024)

    assert retriever.calls == [
        {"law_names": ["근로기준법", "근로기준법 시행령", "근로기준법 시행규칙"]}
    ]
    audit = db_session.scalar(
        select(AnswerAudit).where(AnswerAudit.request_id == result.request_id)
    )
    assert audit is not None
    # The scope actually applied by the retriever, not the one requested.
    assert audit.retrieval_params["law_scope"] == ["근로기준법"]


@pytest.mark.db
def test_question_naming_no_statute_searches_the_whole_index(db_session) -> None:
    retriever = RecordingRetriever()
    service = QueryService(
        db_session, Settings(), retriever, Prompter(Settings(), Counter()), RetryProvider()
    )

    result = service.run("해고 예고?", date(2026, 2, 1), [1.0] * 1024)

    assert retriever.calls == [{}]
    audit = db_session.scalar(
        select(AnswerAudit).where(AnswerAudit.request_id == result.request_id)
    )
    assert audit is not None and audit.retrieval_params["law_scope"] == []


@pytest.mark.db
def test_audit_records_an_empty_scope_when_the_retriever_fell_back(db_session) -> None:
    # The question names a statute, but the retriever searched the whole index.
    retriever = RecordingRetriever(applied=())
    service = QueryService(
        db_session, Settings(), retriever, Prompter(Settings(), Counter()), RetryProvider()
    )

    result = service.run("최저임금법상 수습 근로자는?", date(2026, 2, 1), [1.0] * 1024)

    assert retriever.calls == [
        {"law_names": ["최저임금법", "최저임금법 시행령", "최저임금법 시행규칙"]}
    ]
    audit = db_session.scalar(
        select(AnswerAudit).where(AnswerAudit.request_id == result.request_id)
    )
    assert audit is not None and audit.retrieval_params["law_scope"] == []


class SanctionRetriever(FakeRetriever):
    """Returns one dense chunk, plus a penalty chunk when cross_article is requested."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def search(self, vector, as_of, k, **kwargs) -> RetrievalOutcome:
        self.calls.append(kwargs)
        if not kwargs.get("cross_article"):
            return RetrievalOutcome([retrieved()], "ok", 1)
        penalty = dataclasses.replace(
            retrieved(),
            chunk_id=9,
            article_no="110",
            distance=None,
            similarity=None,
            origin="cross_article",
            referenced_from=("근로기준법", "26"),
        )
        return RetrievalOutcome(
            [retrieved(), penalty], "ok", 1, cross_article_added=1, cross_article_dropped=3
        )


@pytest.mark.db
def test_sanction_question_requests_cross_article_evidence_and_audits_it(db_session) -> None:
    retriever = SanctionRetriever()
    service = QueryService(
        db_session, Settings(), retriever, Prompter(Settings(), Counter()), GroundedProvider()
    )

    result = service.run(
        "해고 예고를 하지 않으면 어떤 처벌을 받나요?", date(2026, 2, 1), [1.0] * 1024
    )

    assert retriever.calls == [{"cross_article": True}]
    assert [(item["article_no"], item["retrieval_origin"]) for item in result.retrieved] == [
        ("26", "dense"),
        ("110", "cross_article"),
    ]
    added = result.retrieved[1]
    assert added["similarity"] is None and added["distance"] is None
    assert result.retrieved[0]["similarity"] is not None
    assert result.retrieved[0]["distance"] is not None
    assert added["cross_article_from"] == {"law_name": "근로기준법", "article_no": "26"}
    assert added["cross_article_reason"] == "referenced_by_penalty_article"
    assert "cross_article_from" not in result.retrieved[0]

    audit = db_session.scalar(
        select(AnswerAudit).where(AnswerAudit.request_id == result.request_id)
    )
    assert audit is not None
    params = audit.retrieval_params
    assert params["cross_article_enabled"] is True
    assert params["cross_article_triggered"] is True
    assert params["cross_article_max"] == 2
    assert params["cross_article_added"] == 1
    assert params["cross_article_dropped_count"] == 3
    assert params["cross_article_suppressed"] is False
    assert params["cross_article_suppression"] == "current"
    assert [(ref["article_no"], ref["retrieval_origin"]) for ref in audit.retrieved_refs] == [
        ("26", "dense"),
        ("110", "cross_article"),
    ]
    dense_ref, added_ref = audit.retrieved_refs
    assert added_ref["distance"] is None and added_ref["similarity"] is None
    assert dense_ref["distance"] is not None and dense_ref["similarity"] is not None
    assert (added_ref["law_name"], added_ref["paragraph_no"]) == ("근로기준법", None)
    assert audit.retrieved_refs[1]["cross_article_from"] == {
        "law_name": "근로기준법",
        "article_no": "26",
    }


@pytest.mark.db
def test_sanction_question_that_names_a_statute_passes_both_options(db_session) -> None:
    retriever = SanctionRetriever()
    service = QueryService(
        db_session, Settings(), retriever, Prompter(Settings(), Counter()), GroundedProvider()
    )

    service.run("근로기준법상 해고 예고 위반의 벌칙은?", date(2026, 2, 1), [1.0] * 1024)

    assert retriever.calls == [
        {
            "law_names": ["근로기준법", "근로기준법 시행령", "근로기준법 시행규칙"],
            "cross_article": True,
        }
    ]


@pytest.mark.db
def test_other_questions_do_not_request_cross_article_evidence(db_session) -> None:
    retriever = SanctionRetriever()
    service = QueryService(
        db_session, Settings(), retriever, Prompter(Settings(), Counter()), GroundedProvider()
    )

    result = service.run("해고 예고는 며칠 전에 해야 하나요?", date(2026, 2, 1), [1.0] * 1024)

    assert retriever.calls == [{}]
    audit = db_session.scalar(
        select(AnswerAudit).where(AnswerAudit.request_id == result.request_id)
    )
    assert audit is not None
    assert audit.retrieval_params["cross_article_triggered"] is False
    assert audit.retrieval_params["cross_article_added"] == 0
    assert [ref["retrieval_origin"] for ref in audit.retrieved_refs] == ["dense"]


@pytest.mark.db
@pytest.mark.parametrize(
    "overrides",
    [{"cross_article_evidence_enabled": False}, {"cross_article_max_articles": 0}],
)
def test_switched_off_setting_never_requests_cross_article_evidence(
    db_session, overrides: dict[str, object]
) -> None:
    settings = Settings(**overrides)
    retriever = SanctionRetriever()
    service = QueryService(
        db_session, settings, retriever, Prompter(settings, Counter()), GroundedProvider()
    )

    result = service.run(
        "해고 예고를 하지 않으면 어떤 처벌을 받나요?", date(2026, 2, 1), [1.0] * 1024
    )

    assert retriever.calls == [{}]
    audit = db_session.scalar(
        select(AnswerAudit).where(AnswerAudit.request_id == result.request_id)
    )
    assert audit is not None and audit.retrieval_params["cross_article_triggered"] is False


class SuppressedRetriever(FakeRetriever):
    def search(self, vector, as_of, k, **kwargs) -> RetrievalOutcome:
        return RetrievalOutcome([retrieved()], "ok", 1, cross_article_suppressed=True)


@pytest.mark.db
def test_audit_records_that_the_penalty_lookup_was_suppressed(db_session) -> None:
    service = QueryService(
        db_session,
        Settings(),
        SuppressedRetriever(),
        Prompter(Settings(), Counter()),
        GroundedProvider(),
    )

    result = service.run(
        "해고 예고를 하지 않으면 어떤 처벌을 받나요?", date(2026, 2, 1), [1.0] * 1024
    )

    audit = db_session.scalar(
        select(AnswerAudit).where(AnswerAudit.request_id == result.request_id)
    )
    assert audit is not None
    params = audit.retrieval_params
    assert params["cross_article_triggered"] is True
    assert params["cross_article_suppressed"] is True
    assert params["cross_article_added"] == 0
    # An audit-only fact: the API response does not carry it.
    assert all("cross_article_suppressed" not in item for item in result.retrieved)
