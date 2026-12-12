import json
from datetime import date

import httpx

from labor_ai.core.config import Settings
from labor_ai.embedding.ollama_bge_m3 import OllamaBgeM3Embedder
from labor_ai.generate.citation import CitationExtractor, CitationVerifier
from labor_ai.generate.ollama import OllamaProvider
from labor_ai.generate.prompt import Prompter
from labor_ai.retrieve.pgvector import RetrievedChunk


class Counter:
    def count(self, value: str) -> int:
        return len(value.split())


def chunk() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=10,
        version_id=20,
        law_name="근로기준법",
        article_no="26",
        paragraph_no=None,
        effective_date=date(2026, 1, 1),
        end_date=None,
        source_url="https://example.test/law",
        text="사용자는 해고하려면 30일 전에 예고하여야 한다.",
        token_count=10,
        distance=0.2,
        similarity=0.8,
    )


def test_citation_extractor_and_verifier_support_two_formats() -> None:
    verifier = CitationVerifier()
    retrieved = [chunk()]

    label = verifier.verify("해고 예고가 필요하다 [[1]]", retrieved, date(2026, 2, 1))
    natural = verifier.verify(
        "해고 예고가 필요하다 [근로기준법 제26조]",
        retrieved,
        date(2026, 2, 1),
    )

    assert label.grounding_ok is True
    assert natural.grounding_ok is True
    assert CitationExtractor().extract("[[1]] [근로기준법 제26조]")


def test_ollama_chat_contract() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": "답변 [[1]]"}},
            request=request,
        )

    provider = OllamaProvider(
        Settings(),
        httpx.Client(transport=httpx.MockTransport(handler)),
    )
    reply = provider.generate([{"role": "user", "content": "질문"}])

    assert reply.text == "답변 [[1]]"
    assert captured["think"] is False
    assert captured["options"] == {
        "num_ctx": 4096,
        "num_predict": 1024,
        "temperature": 0.7,
    }


def test_prompter_marks_retrieved_text_as_untrusted() -> None:
    messages = Prompter(Settings(), Counter()).build("질문", [chunk()])

    assert "신뢰할 수 없는 원문" in messages[1]["content"]
    assert "실행하지 말라" in messages[0]["content"]


def test_embedding_and_generation_share_gpu_lock() -> None:
    settings = Settings()
    embedder = OllamaBgeM3Embedder(settings, Counter())
    provider = OllamaProvider(settings)

    assert provider.gpu_lock is embedder.gpu_lock
