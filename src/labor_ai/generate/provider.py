from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class LLMUnavailableError(RuntimeError):
    pass


class ContextOverflowError(RuntimeError):
    pass


@dataclass(frozen=True)
class Reply:
    text: str
    model_version: str
    provider: str


class LLMProvider(Protocol):
    model_version: str
    provider: str

    def generate(self, messages: list[dict[str, str]]) -> Reply: ...
