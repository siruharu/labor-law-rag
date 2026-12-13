from __future__ import annotations

from typing import Any

import httpx

from labor_ai.core.config import Settings
from labor_ai.embedding.ollama_bge_m3 import GPU_LOCK
from labor_ai.generate.provider import (
    ContextOverflowError,
    LLMUnavailableError,
    Reply,
)


class OllamaProvider:
    provider = "ollama"
    external = False

    def __init__(
        self,
        settings: Settings,
        client: httpx.Client | None = None,
        gpu_lock: Any | None = None,
    ) -> None:
        self.settings = settings
        self.model_version = settings.llm_model
        self.client = client or httpx.Client(timeout=settings.llm_timeout_seconds)
        self.gpu_lock = gpu_lock or GPU_LOCK
        self.last_prompt_eval_count: int | None = None

    def generate(self, messages: list[dict[str, str]]) -> Reply:
        payload = {
            "model": self.settings.llm_model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {
                "num_ctx": self.settings.llm_num_ctx,
                "num_predict": self.settings.llm_max_output_tokens,
                "temperature": self.settings.llm_temperature,
            },
        }
        try:
            with self.gpu_lock:
                response = self.client.post(
                    f"{self.settings.ollama_url.rstrip('/')}/api/chat",
                    json=payload,
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 400 and "context" in error.response.text.lower():
                raise ContextOverflowError("Ollama context window exceeded") from error
            raise LLMUnavailableError("Ollama returned an HTTP error") from error
        except httpx.HTTPError as error:
            raise LLMUnavailableError("Ollama chat request failed") from error
        body: dict[str, Any] = response.json()
        prompt_eval_count = body.get("prompt_eval_count")
        self.last_prompt_eval_count = (
            prompt_eval_count if isinstance(prompt_eval_count, int) else None
        )
        message = body.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise LLMUnavailableError("Ollama response has no message content")
        return Reply(message["content"], self.model_version, self.provider)
