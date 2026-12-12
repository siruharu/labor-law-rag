from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

BASE_URL = "https://www.law.go.kr/DRF/"


@dataclass(frozen=True)
class LawVersion:
    law_id: str
    law_name: str
    department: str | None
    mst: str
    promulgated_date: date
    effective_date: date
    status: str
    source_url: str


@dataclass(frozen=True)
class LawResponse:
    content: bytes
    source_url: str


def redact_oc(url: str) -> str:
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key.upper() != "OC"]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def redact_error(value: str) -> str:
    return re.sub(r"([?&]OC=)[^&\s]+", r"\1[REDACTED]", value, flags=re.IGNORECASE)


def _find_records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        if "법령일련번호" in value and "법령ID" in value:
            return [value]
        records: list[dict[str, Any]] = []
        for child in value.values():
            records.extend(_find_records(child))
        return records
    if isinstance(value, list):
        records = []
        for child in value:
            records.extend(_find_records(child))
        return records
    return []


def _parse_date(value: str) -> date:
    return date(int(value[:4]), int(value[4:6]), int(value[6:8]))


class LawGoKrAdapter:
    def __init__(
        self,
        oc: str,
        client: httpx.Client | None = None,
        base_url: str = BASE_URL,
    ) -> None:
        self.oc = oc
        self.client = client or httpx.Client(timeout=20.0, follow_redirects=False)
        self.base_url = base_url.rstrip("/")

    def list_versions(self, law_name: str) -> list[LawVersion]:
        try:
            response = self.client.get(
                f"{self.base_url}/lawSearch.do",
                params={
                    "OC": self.oc,
                    "target": "eflaw",
                    "query": law_name,
                    "type": "JSON",
                    "display": 100,
                },
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            url = redact_error(str(error.request.url)) if error.request else "lawSearch.do"
            raise RuntimeError(f"LawGoKr list request failed: {url}") from None
        try:
            payload = response.json()
        except ValueError as error:
            raise ValueError("LawGoKr version list was not JSON") from error
        versions = []
        for item in _find_records(payload):
            if item.get("법령명한글") != law_name:
                continue
            detail_url = redact_oc(str(item.get("법령상세링크", "")))
            versions.append(
                LawVersion(
                    law_id=str(item["법령ID"]),
                    law_name=str(item["법령명한글"]),
                    department=item.get("소관부처명"),
                    mst=str(item["법령일련번호"]),
                    promulgated_date=_parse_date(str(item["공포일자"])),
                    effective_date=_parse_date(str(item["시행일자"])),
                    status=str(item.get("현행연혁코드", "")),
                    source_url=detail_url,
                )
            )
        if not versions:
            raise LookupError(f"law not found: {law_name}")
        return sorted(versions, key=lambda item: item.effective_date)

    def fetch(self, version: LawVersion) -> LawResponse:
        try:
            response = self.client.get(
                f"{self.base_url}/lawService.do",
                params={
                    "OC": self.oc,
                    "target": "eflaw",
                    "MST": version.mst,
                    "efYd": version.effective_date.strftime("%Y%m%d"),
                    "type": "JSON",
                },
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            url = redact_error(str(error.request.url)) if error.request else "lawService.do"
            raise RuntimeError(f"LawGoKr body request failed: {url}") from None
        if not response.content.lstrip().startswith(b"{"):
            raise ValueError("LawGoKr body response was not JSON")
        try:
            payload = json.loads(response.content)
        except json.JSONDecodeError as error:
            raise ValueError("LawGoKr body response was invalid JSON") from error
        if not isinstance(payload, dict) or "법령" not in payload:
            raise ValueError("LawGoKr body response has no 법령 root")
        return LawResponse(content=response.content, source_url=redact_oc(str(response.url)))

