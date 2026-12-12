from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from labor_ai.core.config import Settings
from labor_ai.db.models import Provision


class TokenCounter(Protocol):
    def count(self, text: str) -> int: ...

    def split(self, text: str, max_tokens: int) -> list[str]: ...


class TransformersTokenCounter:
    def __init__(self, model_name: str = "BAAI/bge-m3", revision: str = "main") -> None:
        from transformers import AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(model_name, revision=revision)  # type: ignore[no-untyped-call]

    def count(self, text: str) -> int:
        return len(self.tokenizer(text, add_special_tokens=True)["input_ids"])

    def split(self, text: str, max_tokens: int) -> list[str]:
        encoded = self.tokenizer(
            text,
            add_special_tokens=False,
            return_offsets_mapping=True,
        )
        offsets = encoded["offset_mapping"]
        token_budget = max_tokens - 2
        parts: list[str] = []
        for start in range(0, len(offsets), token_budget):
            window = offsets[start : start + token_budget]
            if not window:
                continue
            part = text[window[0][0] : window[-1][1]].strip()
            if part:
                parts.append(part)
        return parts


@dataclass(frozen=True)
class ChunkDraft:
    provision_id: int
    version_id: int
    text: str
    token_count: int


class Chunker:
    def __init__(self, settings: Settings, tokenizer: TokenCounter) -> None:
        self.settings = settings
        self.tokenizer = tokenizer

    def chunk(self, provisions: list[Provision]) -> list[ChunkDraft]:
        drafts: list[ChunkDraft] = []
        for provision in provisions:
            header = display_article_no(provision.article_no)
            if provision.title:
                header += f"({provision.title})"
            source = f"{header} {provision.text}".strip()
            if self.tokenizer.count(source) <= self.settings.chunk_split_threshold:
                parts = [source]
            else:
                parts = [
                    part if part.startswith(header) else f"{header} {part}".strip()
                    for part in self.tokenizer.split(
                        provision.text,
                        self.settings.chunk_input_max_tokens - self.tokenizer.count(header),
                    )
                ]
            for part in parts:
                token_count = self.tokenizer.count(part)
                if token_count > self.settings.chunk_input_max_tokens:
                    raise ValueError("chunk exceeds chunk_input_max_tokens")
                drafts.append(ChunkDraft(provision.id, provision.version_id, part, token_count))
        return drafts


def display_article_no(article_no: str) -> str:
    number, separator, branch = article_no.partition("-")
    return f"제{number}조의{branch}" if separator and branch else f"제{number}조"

