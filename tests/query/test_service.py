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

    def search(self, vector, as_of, k) -> RetrievalOutcome:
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
        def search(self, vector, as_of, k) -> RetrievalOutcome:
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
