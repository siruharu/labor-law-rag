from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ParsedProvision:
    article_no: str
    paragraph_no: str | None
    title: str | None
    text: str


@dataclass(frozen=True)
class ParsedLaw:
    law_id: str
    law_name: str
    department: str | None
    promulgated_date: str
    effective_date: str
    provisions: list[ParsedProvision]


def _as_list(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        return value
    raise ValueError("expected dict or list of dicts")


def _text(value: Any) -> str:
    """Text of a 조문내용/항내용/호내용/목내용 field.

    The API usually returns a string, but a 목 with numbered sub-entries comes back as
    nested lists of strings. Join those in order instead of storing their repr.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return " ".join(part for part in (_text(item) for item in value) if part)
    raise ValueError(f"unexpected text value type: {type(value).__name__}")


def _article_no(article: dict[str, Any]) -> str:
    number = str(article.get("조문번호", "")).strip()
    branch = str(article.get("조문가지번호", "")).strip()
    if not number:
        raise ValueError("article has no 조문번호")
    return f"{number}-{branch}" if branch else number


def _paragraph_text(paragraph: dict[str, Any]) -> str:
    unknown = set(paragraph) - {"항번호", "항내용", "호"}
    if unknown:
        raise ValueError(f"unknown paragraph keys: {sorted(unknown)}")
    text = _text(paragraph.get("항내용"))
    for item in _as_list(paragraph.get("호")):
        unknown = set(item) - {"호번호", "호내용", "목"}
        if unknown:
            raise ValueError(f"unknown item keys: {sorted(unknown)}")
        item_text = _text(item.get("호내용"))
        for mok in _as_list(item.get("목")):
            unknown = set(mok) - {"목번호", "목내용"}
            if unknown:
                raise ValueError(f"unknown subitem keys: {sorted(unknown)}")
            mok_text = _text(mok.get("목내용"))
            if mok_text:
                item_text = f"{item_text} {mok_text}".strip()
        if item_text:
            text = f"{text} {item_text}".strip()
    return text


def _article_body(value: str, article_no: str) -> str:
    pattern = rf"^\s*제{re.escape(article_no.split('-')[0])}조(?:의\d+)?(?:\([^)]*\))?\s*"
    return re.sub(pattern, "", value, count=1).strip()


class LawParser:
    def parse(self, payload: bytes | str | dict[str, Any]) -> ParsedLaw:
        import json

        data = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
        root = data.get("법령")
        if not isinstance(root, dict):
            raise ValueError("payload has no 법령 object")
        info = root.get("기본정보")
        if not isinstance(info, dict):
            raise ValueError("payload has no 기본정보")
        article_root = root.get("조문", {})
        if not isinstance(article_root, dict):
            raise ValueError("payload has invalid 조문 object")
        provisions: list[ParsedProvision] = []
        for article in _as_list(article_root.get("조문단위")):
            if article.get("조문여부") == "전문":
                continue
            article_no = _article_no(article)
            paragraphs = _as_list(article.get("항"))
            prefix = _article_body(_text(article.get("조문내용")), article_no)
            if not paragraphs:
                text = prefix
                if not text:
                    raise ValueError(f"article has no text: {article_no}")
                provisions.append(ParsedProvision(article_no, None, article.get("조문제목"), text))
                continue
            for index, paragraph in enumerate(paragraphs):
                paragraph_no = str(paragraph.get("항번호", "")).strip() or None
                text = _paragraph_text(paragraph)
                if index == 0 and prefix:
                    text = f"{prefix} {text}".strip()
                if not text:
                    raise ValueError(f"paragraph has no text: {article_no}")
                provisions.append(
                    ParsedProvision(
                        article_no,
                        paragraph_no,
                        article.get("조문제목"),
                        text,
                    )
                )
        if not provisions:
            raise ValueError("payload has no provisions")
        return ParsedLaw(
            law_id=str(info["법령ID"]),
            law_name=str(info.get("법령명_한글", info.get("법령명한글", ""))),
            department=info.get("소관부처명"),
            promulgated_date=str(info["공포일자"]),
            effective_date=str(info["시행일자"]),
            provisions=provisions,
        )
