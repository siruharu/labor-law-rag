"""Checks against the real Claude API.

Skipped unless the operator opted in with ALLOW_EXTERNAL_LLM=true (environment or .env) and
credentials exist: ANTHROPIC_API_KEY, or a sign-in the SDK finds itself (`ant auth login`).
Running these sends the question and the statute text below to Anthropic and is billed.
"""

from datetime import date

import anthropic
import pytest
from pydantic import SecretStr

from labor_ai.core.config import Settings
from labor_ai.generate.citation import CitationVerifier
from labor_ai.generate.prompt import Prompter, get_llm_token_counter, is_refusal
from labor_ai.generate.provider import LLMUnavailableError
from labor_ai.generate.providers.claude import ClaudeProvider
from labor_ai.retrieve.pgvector import RetrievedChunk

pytestmark = pytest.mark.integration

AS_OF = date(2026, 12, 12)
CHUNK = RetrievedChunk(
    chunk_id=1,
    version_id=1,
    law_name="근로기준법",
    article_no="26",
    paragraph_no=None,
    effective_date=date(2026, 12, 10),
    end_date=None,
    source_url="https://example.test/law",
    text=(
        "근로기준법 제26조(해고의 예고)\n사용자는 근로자를 해고(경영상 이유에 의한 해고를 "
        "포함한다)하려면 적어도 30일 전에 예고를 하여야 하고, 30일 전에 예고를 하지 "
        "아니하였을 때에는 30일분 이상의 통상임금을 지급하여야 한다."
    ),
    token_count=0,
    distance=0.2,
    similarity=0.8,
)


@pytest.fixture(scope="module")
def settings() -> Settings:
    loaded = Settings()
    if not loaded.allow_external_llm:
        pytest.skip("external LLM not enabled (ALLOW_EXTERNAL_LLM=true)")
    if not _has_credentials(loaded):
        pytest.skip("no Claude API credentials (ANTHROPIC_API_KEY or `ant auth login`)")
    return loaded


def _has_credentials(settings: Settings) -> bool:
    key = settings.anthropic_api_key
    if key is not None and key.get_secret_value():
        return True
    try:
        client = anthropic.Anthropic()
    except anthropic.AnthropicError:
        return False
    return bool(client.api_key or client.auth_token or client.credentials is not None)


def _prompter(settings: Settings) -> Prompter:
    counter = get_llm_token_counter(settings.llm_tokenizer_model, settings.llm_tokenizer_revision)
    return Prompter(settings, counter)


def test_real_claude_answer_passes_citation_verification(settings: Settings) -> None:
    prompter = _prompter(settings)
    messages = prompter.build("해고하려면 며칠 전에 예고해야 하나요?", [CHUNK])

    reply = ClaudeProvider(settings).generate(messages)

    assert reply.provider == "claude"
    assert reply.model_version
    assert not is_refusal(reply.text)
    assert "30일" in reply.text
    report = CitationVerifier().verify(reply.text, prompter.last_packed, AS_OF)
    assert report.grounding_ok, reply.text


def test_real_claude_refuses_when_context_has_no_answer(settings: Settings) -> None:
    messages = _prompter(settings).build("최저임금은 올해 얼마인가요?", [CHUNK])

    reply = ClaudeProvider(settings).generate(messages)

    assert is_refusal(reply.text), reply.text


def test_real_api_rejects_a_bad_key_as_unavailable(settings: Settings) -> None:
    bad = settings.model_copy(update={"anthropic_api_key": SecretStr("sk-ant-invalid")})
    messages = _prompter(settings).build("해고하려면 며칠 전에 예고해야 하나요?", [CHUNK])

    with pytest.raises(LLMUnavailableError) as caught:
        ClaudeProvider(bad).generate(messages)

    assert "sk-ant-invalid" not in str(caught.value)
