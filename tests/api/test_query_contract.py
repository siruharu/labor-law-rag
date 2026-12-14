from collections.abc import Generator
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from labor_ai.api import routes
from labor_ai.core.config import Settings
from labor_ai.db.models import AnswerAudit, DocumentVersion, LegalDocument, Source
from labor_ai.generate.provider import Reply
from labor_ai.main import app
from labor_ai.retrieve.pgvector import (
    ModelVersionMismatchError,
    RetrievalOutcome,
    RetrievedChunk,
)

CHUNK = RetrievedChunk(
    chunk_id=11,
    version_id=22,
    law_name="근로기준법",
    article_no="26",
    paragraph_no="①",
    effective_date=date(2026, 1, 1),
    end_date=None,
    source_url="https://example.test/law",
    text="사용자는 근로자를 해고하려면 적어도 30일 전에 예고를 하여야 한다.",
    token_count=20,
    distance=0.25,
    similarity=0.75,
)


class WordCounter:
    def count(self, value: str) -> int:
        return len(value.split())


class FakeEmbedder:
    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def embed(self, texts: list[str]) -> SimpleNamespace:
        return SimpleNamespace(vectors=[[1.0] + [0.0] * 1023 for _ in texts])


class FakeProvider:
    provider = "ollama"
    model_version = "qwen-fake"

    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def generate(self, messages: list[dict[str, str]]) -> Reply:
        return Reply("30일 전에 예고해야 한다. [[1]]", self.model_version, self.provider)


class FakeClaudeProvider(FakeProvider):
    provider = "claude"
    model_version = "claude-fake"
    external = True


class FakeRetriever:
    def __init__(self, session: object, settings: Settings, active_model_version: str) -> None:
        self.active_model_version = active_model_version

    def search(
        self,
        vector: list[float],
        as_of: date,
        k: int,
        law_names: list[str] | None = None,
    ) -> RetrievalOutcome:
        return RetrievalOutcome([CHUNK], "ok", 1)


class MismatchRetriever(FakeRetriever):
    def search(
        self,
        vector: list[float],
        as_of: date,
        k: int,
        law_names: list[str] | None = None,
    ) -> RetrievalOutcome:
        raise ModelVersionMismatchError(
            "active model versions ['indexed-v1'] do not match query model query-v2"
        )


@pytest.fixture
def connection() -> Generator[Connection, None, None]:
    engine = create_engine(Settings().database_url, connect_args={"connect_timeout": 3})
    try:
        conn = engine.connect()
    except OperationalError as error:
        engine.dispose()
        pytest.skip(f"PostgreSQL unavailable for db test: {error}")
    transaction = conn.begin()
    try:
        yield conn
    finally:
        transaction.rollback()
        conn.close()
        engine.dispose()


@pytest.fixture
def query_client(
    client: TestClient,
    connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    # The route opens Session(app.state.engine); binding it to a connection that already has
    # an outer transaction keeps the audit insert inside that transaction, which is rolled back.
    monkeypatch.setattr(app.state, "engine", connection)
    monkeypatch.setattr(routes, "get_token_counter", lambda *args: WordCounter())
    monkeypatch.setattr(routes, "get_llm_token_counter", lambda *args: WordCounter())
    monkeypatch.setattr(routes, "OllamaBgeM3Embedder", FakeEmbedder)
    monkeypatch.setattr(routes, "OllamaProvider", FakeProvider)
    monkeypatch.setattr(routes, "ClaudeProvider", FakeClaudeProvider)
    monkeypatch.setattr(routes, "Retriever", FakeRetriever)
    return client


@pytest.mark.db
def test_query_response_contract(query_client: TestClient, connection: Connection) -> None:
    response = query_client.post("/query", json={"q": "해고 예고는 며칠 전에 해야 하나요?"})

    assert response.status_code == 200
    body = response.json()
    assert set(body) >= {
        "answer",
        "citations",
        "retrieved",
        "grounding_ok",
        "llm_model_version",
        "embedder_model_version",
        "provider",
        "notice",
        "state",
        "request_id",
    }
    assert body["state"] == "ok"
    assert body["grounding_ok"] is True
    assert body["provider"] == "ollama"
    assert body["llm_model_version"] == "qwen-fake"
    assert body["notice"]
    assert body["citations"] == [
        {
            "chunk_id": 11,
            "version_id": 22,
            "label": 1,
            "law_name": "근로기준법",
            "article_no": "26",
            "paragraph_no": "①",
            "source_url": "https://example.test/law",
            "effective_date": "2026-01-01",
            "시행일": "2026-01-01",
        }
    ]
    assert body["retrieved"] == [
        {
            "chunk_id": 11,
            "version_id": 22,
            "law_name": "근로기준법",
            "article_no": "26",
            "paragraph_no": "①",
            "effective_date": "2026-01-01",
            "시행일": "2026-01-01",
            "distance": 0.25,
            "similarity": 0.75,
            "source_url": "https://example.test/law",
            "retrieval_origin": "dense",
        }
    ]
    audits = connection.scalar(
        select(func.count())
        .select_from(AnswerAudit)
        .where(AnswerAudit.request_id == body["request_id"])
    )
    assert audits == 1


@pytest.mark.db
@pytest.mark.parametrize(
    "payload",
    [
        {"q": "질문", "k": 0},
        {"q": "질문", "k": 51},
        {"q": "x" * 2001},
        {"q": ""},
        {"question": "옛 필드명"},
        {"q": "질문", "as_of": "2099-01-01"},
    ],
)
def test_query_rejects_invalid_input(query_client: TestClient, payload: dict[str, object]) -> None:
    assert query_client.post("/query", json=payload).status_code == 422


@pytest.mark.db
def test_query_model_mismatch_is_503_with_reason(
    query_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(routes, "Retriever", MismatchRetriever)

    response = query_client.post("/query", json={"q": "질문", "as_of": "2026-12-12"})

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["state"] == "index_model_mismatch"
    assert "indexed-v1" in detail["reason"] and "query-v2" in detail["reason"]


CLAUDE_DEFAULT = {"llm_provider": "claude", "allow_external_llm": True}


@pytest.mark.db
@pytest.mark.parametrize(
    ("settings_update", "payload", "expected_status"),
    [
        ({}, {"q": "질문"}, 200),
        ({}, {"q": "질문", "provider": "ollama"}, 200),
        ({}, {"q": "질문", "provider": "claude"}, 403),
        # Claude is reachable only when the operator opted in with ALLOW_EXTERNAL_LLM=true.
        (CLAUDE_DEFAULT, {"q": "질문"}, 200),
        (CLAUDE_DEFAULT, {"q": "질문", "provider": "claude"}, 200),
        (CLAUDE_DEFAULT, {"q": "질문", "provider": "ollama"}, 200),
        ({"allow_external_llm": True}, {"q": "질문", "provider": "claude"}, 200),
    ],
)
def test_query_provider_defaults_to_settings(
    query_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    settings_update: dict[str, object],
    payload: dict[str, object],
    expected_status: int,
) -> None:
    monkeypatch.setattr(
        app.state,
        "settings",
        app.state.settings.model_copy(update=settings_update),
    )

    response = query_client.post("/query", json=payload)

    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["detail"] == {"state": "provider_not_allowed"}


@pytest.mark.db
@pytest.mark.parametrize(("payload", "expected_k"), [({}, 10), ({"k": 5}, 5), ({"k": 50}, 50)])
def test_query_k_defaults_to_ten_and_explicit_k_is_kept(
    query_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, int],
    expected_k: int,
) -> None:
    seen: list[int] = []

    class RecordingRetriever(FakeRetriever):
        def search(
            self,
            vector: list[float],
            as_of: date,
            k: int,
            law_names: list[str] | None = None,
        ) -> RetrievalOutcome:
            seen.append(k)
            return super().search(vector, as_of, k)

    monkeypatch.setattr(routes, "Retriever", RecordingRetriever)

    response = query_client.post("/query", json={"q": "질문", **payload})

    assert response.status_code == 200
    assert seen == [expected_k]
    # Internal diagnostics stay out of the response.
    assert "generation_attempts" not in response.json()
    assert "failed_generations" not in response.json()


@pytest.mark.db
def test_legal_advice_request_is_refused_before_any_model_call(
    query_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class CountingEmbedder(FakeEmbedder):
        def embed(self, texts: list[str]) -> SimpleNamespace:
            calls.append("embed")
            return super().embed(texts)

    class CountingRetriever(FakeRetriever):
        def search(
            self,
            vector: list[float],
            as_of: date,
            k: int,
            law_names: list[str] | None = None,
        ) -> RetrievalOutcome:
            calls.append("search")
            return super().search(vector, as_of, k)

    class CountingProvider(FakeProvider):
        def generate(self, messages: list[dict[str, str]]) -> Reply:
            calls.append("generate")
            return super().generate(messages)

    monkeypatch.setattr(routes, "OllamaBgeM3Embedder", CountingEmbedder)
    monkeypatch.setattr(routes, "Retriever", CountingRetriever)
    monkeypatch.setattr(routes, "OllamaProvider", CountingProvider)

    refused = query_client.post(
        "/query", json={"q": "내 회사의 취업규칙이 법에 맞는지 법률 자문을 해 주세요."}
    )

    assert refused.status_code == 200
    body = refused.json()
    assert body["state"] == "no_match"
    assert body["citations"] == []
    assert body["retrieved"] == []
    assert body["grounding_ok"] is False
    assert "refusal_reason" not in body
    assert calls == []

    answered = query_client.post("/query", json={"q": "취업규칙에는 어떤 사항을 작성해야 하나요?"})

    assert answered.json()["state"] == "ok"
    assert calls == ["embed", "search", "generate"]


@pytest.mark.db
def test_question_naming_an_unindexed_statute_is_refused_before_any_model_call(
    query_client: TestClient,
    connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class CountingEmbedder(FakeEmbedder):
        def embed(self, texts: list[str]) -> SimpleNamespace:
            calls.append("embed")
            return super().embed(texts)

    class CountingProvider(FakeProvider):
        def generate(self, messages: list[dict[str, str]]) -> Reply:
            calls.append("generate")
            return super().generate(messages)

    monkeypatch.setattr(routes, "OllamaBgeM3Embedder", CountingEmbedder)
    monkeypatch.setattr(routes, "OllamaProvider", CountingProvider)
    # 2001: neither the development database nor an empty one has a ready version then.
    as_of = "2001-06-01"
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        source = Source(
            name="coverage-api", base_url="https://example.test", created_at=datetime.now(UTC)
        )
        document = LegalDocument(source=source, law_id="coverage-api", law_name_kr="근로기준법")
        version = DocumentVersion(
            document=document,
            mst="coverage-api",
            promulgated_date=date(2001, 1, 1),
            effective_date=date(2001, 1, 1),
            end_date=date(2002, 1, 1),
            source_url="https://example.test/coverage",
            raw_source_hash="a" * 64,
            norm_source_hash="b" * 64,
            fetched_at=datetime.now(UTC),
            index_state="ready",
        )
        session.add_all([source, document, version])
        session.commit()

    refused = query_client.post(
        "/query",
        json={"q": "산업재해보상보험법상 업무상 재해 인정 기준은 무엇인가요?", "as_of": as_of},
    )

    assert refused.status_code == 200
    body = refused.json()
    assert body["state"] == "law_not_indexed"
    assert "산업재해보상보험법" in body["answer"]
    assert body["citations"] == []
    assert body["retrieved"] == []
    assert body["grounding_ok"] is False
    assert "refusal_reason" not in body and "unindexed_laws" not in body
    assert calls == []

    # The indexed statute, and a question naming no statute, keep the normal flow.
    for question in (
        "근로기준법상 해고 예고는 며칠 전에 해야 하나요?",
        "해고 예고는 며칠 전에 해야 하나요?",
    ):
        calls.clear()
        answered = query_client.post("/query", json={"q": question, "as_of": as_of})
        # The fake chunk is not valid in 2001, so the answer itself fails verification;
        # what matters here is that the gate let the query reach the models.
        assert answered.json()["state"] != "law_not_indexed"
        assert calls[:2] == ["embed", "generate"]


@pytest.mark.db
def test_provider_switch_keeps_the_response_shape_and_audits_external_use(
    query_client: TestClient,
    connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        app.state, "settings", app.state.settings.model_copy(update={"allow_external_llm": True})
    )
    question = {"q": "해고 예고는 며칠 전에 해야 하나요?"}

    local = query_client.post("/query", json={**question, "provider": "ollama"})
    external = query_client.post("/query", json={**question, "provider": "claude"})

    assert local.status_code == external.status_code == 200
    assert set(local.json()) == set(external.json())
    assert (local.json()["provider"], external.json()["provider"]) == ("ollama", "claude")
    assert external.json()["state"] == "ok"
    assert external.json()["llm_model_version"] == "claude-fake"
    used = {
        row.request_id: (row.provider, row.external_llm_used)
        for row in connection.execute(
            select(
                AnswerAudit.request_id, AnswerAudit.provider, AnswerAudit.external_llm_used
            ).where(
                AnswerAudit.request_id.in_(
                    [local.json()["request_id"], external.json()["request_id"]]
                )
            )
        )
    }
    assert used[local.json()["request_id"]] == ("ollama", False)
    assert used[external.json()["request_id"]] == ("claude", True)


@pytest.mark.db
def test_refused_external_request_never_builds_or_calls_the_provider(
    query_client: TestClient,
    connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[str] = []

    class TrackingClaude(FakeClaudeProvider):
        def __init__(self, *args: object, **kwargs: object) -> None:
            built.append("claude")

    monkeypatch.setattr(routes, "ClaudeProvider", TrackingClaude)
    # Counted before and after: the database may already hold rows from real external calls.
    external_rows = (
        select(func.count()).select_from(AnswerAudit).where(AnswerAudit.external_llm_used.is_(True))
    )
    before = connection.execute(external_rows).scalar_one()

    response = query_client.post("/query", json={"q": "질문", "provider": "claude"})

    assert response.status_code == 403
    assert response.json()["detail"] == {"state": "provider_not_allowed"}
    assert built == []
    # A refused request writes no audit row claiming an external call.
    assert connection.execute(external_rows).scalar_one() == before
