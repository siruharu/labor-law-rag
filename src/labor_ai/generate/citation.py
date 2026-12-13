from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from labor_ai.retrieve.pgvector import RetrievedChunk


@dataclass(frozen=True)
class Citation:
    label: int | None
    law_name: str | None
    article_no: str | None


@dataclass(frozen=True)
class CitationReport:
    chunk_in_set: bool
    version_asof_ok: bool
    text_matches: bool | None
    citations_resolved: list[dict[str, object]]
    # False when nothing is left once the citation markers are taken out of the answer.
    has_content: bool = True

    @property
    def grounding_ok(self) -> bool:
        return (
            self.has_content
            and self.chunk_in_set
            and self.version_asof_ok
            and (self.text_matches is None or self.text_matches)
        )


class CitationExtractor:
    label_pattern = re.compile(r"\[\[(\d+)\]\]")
    natural_pattern = re.compile(r"\[([^\[\]]+?)\s+제(\d+)조(?:의(\d+))?\]")

    def extract(self, answer: str) -> list[Citation]:
        citations = [
            Citation(int(match.group(1)), None, None)
            for match in self.label_pattern.finditer(answer)
        ]
        citations.extend(
            Citation(
                None,
                match.group(1).strip(),
                f"{match.group(2)}-{match.group(3)}" if match.group(3) else match.group(2),
            )
            for match in self.natural_pattern.finditer(answer)
        )
        return citations

    def has_content(self, answer: str) -> bool:
        """Return True when the answer says something besides its citation markers.

        A reply such as "[[1]]" points at a real chunk but answers nothing, so a valid
        citation must not stand in for the answer itself.
        """
        body = self.natural_pattern.sub("", self.label_pattern.sub("", answer))
        return any(character.isalnum() for character in body)


class CitationVerifier:
    # v2: an answer made only of citation markers no longer passes grounding.
    version = "v2"

    def __init__(self, extractor: CitationExtractor | None = None) -> None:
        self.extractor = extractor or CitationExtractor()

    def verify(
        self,
        answer: str,
        retrieved: list[RetrievedChunk],
        as_of: date,
    ) -> CitationReport:
        citations = self.extractor.extract(answer)
        if not citations:
            return CitationReport(False, False, False, [])
        resolved: list[dict[str, object]] = []
        chunk_ok = True
        version_ok = True
        text_ok: bool | None = None
        for citation in citations:
            candidates = retrieved
            if citation.label is not None:
                index = citation.label - 1
                candidates = [retrieved[index]] if 0 <= index < len(retrieved) else []
            else:
                candidates = [
                    item
                    for item in candidates
                    if item.law_name == citation.law_name and item.article_no == citation.article_no
                ]
            if not candidates:
                chunk_ok = False
                continue
            chunk = candidates[0]
            in_range = chunk.effective_date <= as_of and (
                chunk.end_date is None or as_of < chunk.end_date
            )
            version_ok = version_ok and in_range
            resolved.append(
                {
                    "chunk_id": chunk.chunk_id,
                    "version_id": chunk.version_id,
                    "label": citation.label,
                    "law_name": chunk.law_name,
                    "article_no": chunk.article_no,
                    "paragraph_no": chunk.paragraph_no,
                    "source_url": chunk.source_url,
                    "effective_date": chunk.effective_date.isoformat(),
                    "시행일": chunk.effective_date.isoformat(),
                }
            )
        unique: list[dict[str, object]] = []
        seen_chunk_ids: set[int] = set()
        for item in resolved:
            chunk_id_value = item["chunk_id"]
            if not isinstance(chunk_id_value, int):
                continue
            chunk_id = chunk_id_value
            if chunk_id not in seen_chunk_ids:
                seen_chunk_ids.add(chunk_id)
                unique.append(item)
        return CitationReport(
            chunk_ok,
            version_ok,
            text_ok,
            unique,
            has_content=self.extractor.has_content(answer),
        )
