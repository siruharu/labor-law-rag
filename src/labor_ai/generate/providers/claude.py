from __future__ import annotations

from typing import Any

import anthropic

from labor_ai.core.config import Settings
from labor_ai.generate.prompt import REFUSAL_TOKEN
from labor_ai.generate.provider import LLMUnavailableError, Reply

# Server-side fallback: when a safety classifier declines the request, the API re-runs it on
# a fallback model inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def build_client(settings: Settings) -> anthropic.Anthropic:
    """Build the SDK client from ANTHROPIC_API_KEY, or the SDK's own credential lookup."""
    key = settings.anthropic_api_key
    timeout = settings.llm_timeout_seconds
    if key is not None and key.get_secret_value():
        return anthropic.Anthropic(api_key=key.get_secret_value(), timeout=timeout)
    return anthropic.Anthropic(timeout=timeout)


class ClaudeProvider:
    """Optional external provider. Sends the question and the retrieved statute text to
    the Claude API, so callers must have checked ALLOW_EXTERNAL_LLM first."""

    provider = "claude"
    external = True

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self.model_version = settings.claude_model
        # Built on first use: a query refused before generation never needs credentials.
        self._client = client

    def generate(self, messages: list[dict[str, str]]) -> Reply:
        system = "\n\n".join(item["content"] for item in messages if item["role"] == "system")
        turns = [
            {"role": item["role"], "content": item["content"]}
            for item in messages
            if item["role"] != "system"
        ]
        try:
            if self._client is None:
                self._client = build_client(self.settings)
            # Typed loosely on purpose: tests inject a stand-in client.
            client: Any = self._client
            # No temperature and no thinking budget: current Claude models reject both.
            # Depth is set with output_config.effort.
            response = client.beta.messages.create(
                model=self.settings.claude_model,
                max_tokens=self.settings.claude_max_tokens,
                system=system,
                messages=turns,
                output_config={"effort": self.settings.claude_effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as error:
            raise LLMUnavailableError("Claude API rejected the credentials") from error
        except anthropic.PermissionDeniedError as error:
            raise LLMUnavailableError("Claude API denied permission") from error
        except anthropic.NotFoundError as error:
            raise LLMUnavailableError("Claude model or endpoint not found") from error
        except anthropic.RateLimitError as error:
            raise LLMUnavailableError("Claude API rate limit reached") from error
        except anthropic.APIStatusError as error:
            raise LLMUnavailableError(f"Claude API returned HTTP {error.status_code}") from error
        except anthropic.APIConnectionError as error:
            raise LLMUnavailableError("Claude API request failed") from error
        except anthropic.AnthropicError as error:
            # Includes missing credentials, raised when the request is built.
            raise LLMUnavailableError("Claude API client error") from error

        model_version = str(getattr(response, "model", None) or self.model_version)
        if response.stop_reason == "refusal":
            # Declined by the whole fallback chain: report it as "no answer", not an outage.
            return Reply(REFUSAL_TOKEN, model_version, self.provider)
        if response.stop_reason == "max_tokens":
            raise LLMUnavailableError("Claude response was cut off at max_tokens")
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text.strip():
            raise LLMUnavailableError("Claude response has no text content")
        return Reply(text, model_version, self.provider)
