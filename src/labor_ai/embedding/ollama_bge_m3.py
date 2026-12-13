from __future__ import annotations

import math
from dataclasses import dataclass
from threading import Lock
from typing import Any, Protocol

import httpx

from labor_ai.core.config import Settings
from labor_ai.ingest.chunker import TokenCounter


class EmbeddingError(RuntimeError):
    pass


class EmbeddingNetworkError(EmbeddingError):
    pass


class EmbeddingTokenLimitError(EmbeddingError):
    pass


class GpuLock(Protocol):
    def __enter__(self) -> Any: ...

    def __exit__(self, *args: Any) -> None: ...


@dataclass(frozen=True)
class EmbeddingBatch:
    vectors: list[list[float]]
    prompt_eval_count: int | None


class OllamaBgeM3Embedder:
    def __init__(
        self,
        settings: Settings,
        tokenizer: TokenCounter,
        client: httpx.Client | None = None,
        gpu_lock: Lock | None = None,
        model_version: str = "bge-m3",
        keep_alive: int | None = None,
    ) -> None:
        self.settings = settings
        self.tokenizer = tokenizer
        self.client = client or httpx.Client(timeout=settings.embedding_timeout_seconds)
        self.gpu_lock = gpu_lock or GPU_LOCK
        self.model_version = model_version
        # Seconds Ollama keeps bge-m3 loaded after the call; None leaves Ollama's default.
        self.keep_alive = keep_alive

    def embed(self, texts: list[str]) -> EmbeddingBatch:
        counts = [self.tokenizer.count(text) for text in texts]
        # The tokenizer count includes the two BERT boundary tokens. Ollama's
        # context budget is the full sequence budget, so reserve both here.
        content_limit = self.settings.embedding_call_max_tokens - 2
        if any(count > content_limit for count in counts):
            raise EmbeddingTokenLimitError("embedding input exceeds embedding_call_max_tokens")
        payload: dict[str, object] = {
            "model": self.settings.ollama_model,
            "input": texts,
            "truncate": False,
            "options": {
                "num_ctx": self.settings.embedding_call_max_tokens,
                "num_batch": self.settings.embedding_call_max_tokens,
            },
        }
        if self.keep_alive is not None:
            payload["keep_alive"] = self.keep_alive
        try:
            with self.gpu_lock:
                response = self.client.post(
                    f"{self.settings.ollama_url.rstrip('/')}/api/embed",
                    json=payload,
                )
                response.raise_for_status()
        except httpx.HTTPError as error:
            raise EmbeddingNetworkError("Ollama embedding request failed") from error
        body = response.json()
        vectors = body.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingError("Ollama embedding response has invalid embeddings")
        observed_count = body.get("prompt_eval_count")
        if observed_count is not None and observed_count != sum(counts):
            raise EmbeddingError("Ollama prompt_eval_count differs from local token count")
        normalized = [self._normalize(vector) for vector in vectors]
        return EmbeddingBatch(normalized, body.get("prompt_eval_count"))

    @staticmethod
    def _normalize(vector: list[float]) -> list[float]:
        if len(vector) != 1024:
            raise EmbeddingError("BGE-M3 embedding dimension must be 1024")
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0 or abs(norm - 1) < 1e-5:
            return vector
        return [value / norm for value in vector]


GPU_LOCK = Lock()


def model_version_from_settings(settings: Settings, tokenizer_revision: str) -> str:
    return (
        f"ollama:{settings.ollama_model}@{settings.ollama_model_digest}"
        f"+tok:{settings.tokenizer_model}@{tokenizer_revision}"
    )


def resolve_ollama_digest(settings: Settings) -> str:
    try:
        response = httpx.post(
            f"{settings.ollama_url.rstrip('/')}/api/show",
            json={"name": settings.ollama_model},
            timeout=settings.embedding_timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
        digest = body.get("digest") or body.get("details", {}).get("digest")
        if isinstance(digest, str) and digest:
            return digest[:12]
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    return settings.ollama_model_digest
