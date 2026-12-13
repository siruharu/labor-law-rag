from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from labor_ai.core.config import Settings
from labor_ai.generate.prompt import REFUSAL_TOKEN, is_refusal
from labor_ai.generate.provider import LLMUnavailableError
from labor_ai.generate.providers import claude as claude_module
from labor_ai.generate.providers.claude import ClaudeProvider

MESSAGES = [
    {"role": "system", "content": "시스템 지시"},
    {"role": "user", "content": "질문과 참고 자료"},
]


def reply(text: str = "30일 전에 예고해야 한다. [[1]]", stop_reason: str = "end_turn") -> Any:
    return SimpleNamespace(
        model="claude-opus-5-5",
        stop_reason=stop_reason,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
    )


class FakeClient:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, allow_external_llm=True, **overrides)


def test_request_shape_and_reply() -> None:
    client = FakeClient(reply())
    provider = ClaudeProvider(settings(), client=client)

    result = provider.generate(MESSAGES)

    assert result.text == "30일 전에 예고해야 한다. [[1]]"
    assert result.provider == "claude"
    assert result.model_version == "claude-opus-5-5"
    assert provider.external is True
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["max_tokens"] == 16000
    assert call["system"] == "시스템 지시"
    assert call["messages"] == [{"role": "user", "content": "질문과 참고 자료"}]
    assert call["output_config"] == {"effort": "medium"}
    assert call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["fallbacks"] == "default"
    # Rejected by current models, so never sent.
    assert "temperature" not in call and "thinking" not in call


def test_retry_conversation_keeps_roles_and_ends_with_user() -> None:
    client = FakeClient(reply())
    retry = [
        *MESSAGES,
        {"role": "assistant", "content": "검증 실패 답변"},
        {"role": "user", "content": "다시 답하라"},
    ]

    ClaudeProvider(settings(), client=client).generate(retry)

    assert [item["role"] for item in client.calls[0]["messages"]] == ["user", "assistant", "user"]


def test_configured_model_effort_and_max_tokens_are_sent() -> None:
    client = FakeClient(reply())
    custom = settings(claude_model="claude-haiku-5-5", claude_effort="low", claude_max_tokens=4096)

    ClaudeProvider(custom, client=client).generate(MESSAGES)

    call = client.calls[0]
    assert (call["model"], call["max_tokens"]) == ("claude-haiku-5-5", 4096)
    assert call["output_config"] == {"effort": "low"}


def test_refusal_becomes_the_no_answer_sentinel() -> None:
    result = ClaudeProvider(
        settings(), client=FakeClient(reply(text="", stop_reason="refusal"))
    ).generate(MESSAGES)

    assert result.text == REFUSAL_TOKEN
    assert is_refusal(result.text)


@pytest.mark.parametrize(
    "response",
    [reply(stop_reason="max_tokens"), reply(text="  "), reply(text="")],
)
def test_truncated_or_empty_reply_is_unavailable(response: Any) -> None:
    with pytest.raises(LLMUnavailableError):
        ClaudeProvider(settings(), client=FakeClient(response)).generate(MESSAGES)


def _status_error(cls: type[anthropic.APIStatusError], status: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(status, request=request), body=None)


@pytest.mark.parametrize(
    "error",
    [
        _status_error(anthropic.AuthenticationError, 401),
        _status_error(anthropic.PermissionDeniedError, 403),
        _status_error(anthropic.NotFoundError, 404),
        _status_error(anthropic.RateLimitError, 429),
        _status_error(anthropic.InternalServerError, 500),
        anthropic.APIConnectionError(
            request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        ),
        anthropic.AnthropicError("no credentials"),
    ],
)
def test_sdk_errors_become_llm_unavailable(error: Exception) -> None:
    with pytest.raises(LLMUnavailableError):
        ClaudeProvider(settings(), client=FakeClient(error)).generate(MESSAGES)


def test_client_is_built_lazily_with_the_configured_key(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[dict[str, Any]] = []
    client = FakeClient(reply())

    def fake_anthropic(**kwargs: Any) -> FakeClient:
        built.append(kwargs)
        return client

    monkeypatch.setattr(claude_module.anthropic, "Anthropic", fake_anthropic)
    provider = ClaudeProvider(settings(anthropic_api_key=SecretStr("sk-test-key")))

    assert built == []  # constructing the provider contacts nothing
    provider.generate(MESSAGES)
    provider.generate(MESSAGES)

    assert len(built) == 1
    assert built[0]["api_key"] == "sk-test-key"


def test_without_a_key_the_sdk_resolves_credentials_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[dict[str, Any]] = []

    def fake_anthropic(**kwargs: Any) -> FakeClient:
        built.append(kwargs)
        return FakeClient(reply())

    monkeypatch.setattr(claude_module.anthropic, "Anthropic", fake_anthropic)
    ClaudeProvider(settings(anthropic_api_key=SecretStr(""))).generate(MESSAGES)

    assert "api_key" not in built[0]


def test_error_message_does_not_carry_the_key() -> None:
    secret = "sk-test-key-value"
    error = _status_error(anthropic.AuthenticationError, 401)
    provider = ClaudeProvider(
        settings(anthropic_api_key=SecretStr(secret)), client=FakeClient(error)
    )

    with pytest.raises(LLMUnavailableError) as caught:
        provider.generate(MESSAGES)

    assert secret not in str(caught.value)
    assert secret not in repr(settings(anthropic_api_key=SecretStr(secret)))


@pytest.mark.parametrize(
    "overrides",
    [
        {"claude_effort": "extreme"},
        {"audit_retention_mode": "archive"},
        {"llm_provider": "claude", "allow_external_llm": False},
        {"claude_max_tokens": 100},
    ],
)
def test_settings_reject_invalid_provider_options(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, **overrides)
