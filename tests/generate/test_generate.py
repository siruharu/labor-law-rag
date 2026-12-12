import dataclasses
import json
from datetime import date

import httpx

from labor_ai.core.config import Settings
from labor_ai.embedding.ollama_bge_m3 import OllamaBgeM3Embedder
from labor_ai.generate.citation import CitationExtractor, CitationVerifier
from labor_ai.generate.ollama import OllamaProvider
from labor_ai.generate.prompt import REFUSAL_TOKEN, Prompter, is_refusal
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


def test_text_matches_is_unchecked_and_excluded_from_grounding() -> None:
    report = CitationVerifier().verify("30일 전에 예고해야 한다 [[1]]", [chunk()], date(2026, 2, 1))

    assert report.text_matches is None
    assert report.chunk_in_set is True and report.version_asof_ok is True
    assert report.grounding_ok is True


def test_unknown_label_fails_grounding() -> None:
    report = CitationVerifier().verify("30일 전에 예고해야 한다 [[7]]", [chunk()], date(2026, 2, 1))

    assert report.chunk_in_set is False
    assert report.grounding_ok is False


def test_prompt_token_count_includes_chat_template_overhead() -> None:
    prompter = Prompter(Settings(), Counter())

    messages = prompter.build("해고 예고는 며칠 전에 해야 하나요?", [chunk()])

    body = sum(Counter().count(item["content"]) for item in messages)
    assert len(messages) == 2
    assert prompter.last_prompt_token_count == body + 5 * 2 + 3
    assert prompter.count_messages(messages) == prompter.last_prompt_token_count


def test_prompt_budget_reserves_output_tokens() -> None:
    # With the word counter the prompt is 75 tokens with one chunk and 86 with two.
    # num_ctx alone (90) would admit both; the budget after the output reservation (80) must not.
    settings = Settings(
        llm_num_ctx=90,
        llm_max_output_tokens=10,
        llm_system_prompt_reserve=0,
        chunk_input_max_tokens=2,
        chunk_split_threshold=1,
        context_max_chunks=5,
    )
    prompter = Prompter(settings, Counter())

    prompter.build("질문", [chunk(), dataclasses.replace(chunk(), chunk_id=11)])

    assert prompter.prompt_budget == 80
    assert [item.chunk_id for item in prompter.last_packed] == [10]
    assert prompter.last_prompt_token_count == 75


def test_refusal_sentinel_is_detected() -> None:
    assert REFUSAL_TOKEN in Prompter.system_prompt
    assert is_refusal("NO_ANSWER")
    assert is_refusal(" NO_ANSWER\n")
    assert not is_refusal("30일 전에 예고해야 한다 [[1]]")
