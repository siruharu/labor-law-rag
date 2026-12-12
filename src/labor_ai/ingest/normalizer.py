from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace

from labor_ai.ingest.parser import ParsedLaw


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalize_law(law: ParsedLaw, raw: bytes) -> tuple[ParsedLaw, str, str]:
    provisions = [replace(item, text=normalize_text(item.text)) for item in law.provisions]
    normalized = replace(law, provisions=provisions)
    normalized_json = json.dumps(
        {
            "law_id": normalized.law_id,
            "effective_date": normalized.effective_date,
            "provisions": [item.__dict__ for item in provisions],
        },
        ensure_ascii=False,
        sort_keys=True,
    ).encode()
    return normalized, hashlib.sha256(raw).hexdigest(), hashlib.sha256(normalized_json).hexdigest()

