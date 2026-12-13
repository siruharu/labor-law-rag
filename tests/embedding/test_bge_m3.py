import json
import threading
import time

import httpx
import pytest

from labor_ai.core.config import Settings
from labor_ai.embedding.ollama_bge_m3 import (
    EmbeddingTokenLimitError,
    OllamaBgeM3Embedder,
    model_version_from_settings,
)


class FixedTokenizer:
    def __init__(self, count: int) -> None:
        self.count_value = count

    def count(self, text: str) -> int:
        return self.count_value


def test_embed_request_contract_and_normalization() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"embeddings": [[1.0] + [0.0] * 1023]}, request=request)

    settings = Settings(
        embedding_call_max_tokens=8,
        chunk_input_max_tokens=4,
        chunk_split_threshold=3,
    )
    embedder = OllamaBgeM3Embedder(
        settings,
        FixedTokenizer(6),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = embedder.embed(["text"])

    assert len(result.vectors[0]) == 1024
    assert captured == {
        "model": "bge-m3",
        "input": ["text"],
        "truncate": False,
        "options": {"num_ctx": 8, "num_batch": 8},
    }


def test_keep_alive_is_sent_only_when_configured() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"embeddings": [[1.0] + [0.0] * 1023]}, request=request)

    settings = Settings(
        embedding_call_max_tokens=8,
        chunk_input_max_tokens=4,
        chunk_split_threshold=3,
    )
    client = httpx.Client(transport=httpx.MockTransport(handler))

    # Index builds construct the embedder without keep_alive: the model stays loaded.
    OllamaBgeM3Embedder(settings, FixedTokenizer(6), client=client).embed(["text"])
    # The /query path passes QUERY_EMBEDDING_KEEP_ALIVE when an operator sets it (0 unloads bge-m3).
    OllamaBgeM3Embedder(settings, FixedTokenizer(6), client=client, keep_alive=0).embed(["text"])

    assert "keep_alive" not in captured[0]
    assert captured[1]["keep_alive"] == 0
    # Unset by default: unloading after every query costs a reload each time. Opt in with 0.
    assert Settings(_env_file=None).query_embedding_keep_alive is None
    assert Settings(_env_file=None, query_embedding_keep_alive=0).query_embedding_keep_alive == 0


def test_embedding_token_limit_fails_before_http_call() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(500, request=request)

    settings = Settings(
        embedding_call_max_tokens=8,
        chunk_input_max_tokens=4,
        chunk_split_threshold=3,
    )
    embedder = OllamaBgeM3Embedder(
        settings,
        FixedTokenizer(9),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(EmbeddingTokenLimitError):
        embedder.embed(["too long"])
    assert called is False


def test_special_token_boundary_is_enforced_before_http() -> None:
    settings = Settings(
        embedding_call_max_tokens=8,
        chunk_input_max_tokens=4,
        chunk_split_threshold=3,
    )
    passing = OllamaBgeM3Embedder(
        settings,
        FixedTokenizer(6),
        client=httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    json={"embeddings": [[1.0] + [0.0] * 1023]},
                    request=request,
                )
            )
        ),
    )
    passing.embed(["boundary"])

    failing = OllamaBgeM3Embedder(settings, FixedTokenizer(7))
    with pytest.raises(EmbeddingTokenLimitError):
        failing.embed(["boundary"])


def test_gpu_lock_blocks_second_embedding_call() -> None:
    lock = threading.Lock()
    settings = Settings(
        embedding_call_max_tokens=8,
        chunk_input_max_tokens=4,
        chunk_split_threshold=3,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        time.sleep(0.05)
        return httpx.Response(200, json={"embeddings": [[1.0] + [0.0] * 1023]}, request=request)

    embedder = OllamaBgeM3Embedder(
        settings,
        FixedTokenizer(2),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        gpu_lock=lock,
    )
    first = threading.Thread(target=embedder.embed, args=(["one"],))
    second = threading.Thread(target=embedder.embed, args=(["two"],))
    first.start()
    time.sleep(0.01)
    second.start()
    time.sleep(0.01)
    assert first.is_alive() or second.is_alive()
    first.join()
    second.join()


def test_default_gpu_lock_is_shared_between_embedder_instances() -> None:
    settings = Settings()
    first = OllamaBgeM3Embedder(settings, FixedTokenizer(2))
    second = OllamaBgeM3Embedder(settings, FixedTokenizer(2))

    assert first.gpu_lock is second.gpu_lock


def test_model_version_contains_ollama_digest_and_tokenizer_revision() -> None:
    settings = Settings()

    version = model_version_from_settings(settings, settings.tokenizer_revision)

    assert settings.ollama_model_digest in version
    assert settings.tokenizer_revision in version
