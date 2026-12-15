"""Golden-set evaluation for the Labor AI /query endpoint.

Usage:
    python eval/run.py --dataset eval/dataset.jsonl

The script sends every dataset question to the real application (in process, through the
FastAPI app), scores the responses and writes one JSON file under eval/runs/. It only measures:
there are no pass/fail thresholds on the metrics themselves. Invalid datasets fail before any
question is sent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np

REQUIRED_FIELDS = ("id", "q", "as_of", "gold_citations", "expected_phrases", "must_refuse")
REFUSAL_STATES = frozenset({"no_match", "out_of_coverage", "law_not_indexed", "grounding_failed"})
RANK_CUTOFFS = (1, 3, 5, 10)
THRESHOLD_CANDIDATES = tuple(round(0.30 + 0.05 * step, 2) for step in range(11))

# Outcome of one request, as the evaluation sees it.
ANSWERED = "answered"  # HTTP 200, state=ok
REFUSED = "refused"  # HTTP 200, one of REFUSAL_STATES
REJECTED = "rejected"  # HTTP 4xx: the request itself was not accepted
ERROR = "error"  # HTTP 5xx or an unknown state


class DatasetError(ValueError):
    """The dataset cannot be evaluated as written."""


Citation = tuple[str, str]


@dataclass(frozen=True)
class Item:
    id: str
    q: str
    as_of: date
    gold: tuple[Citation, ...]
    expected_phrases: tuple[str, ...]
    must_refuse: bool


@dataclass
class ItemResult:
    id: str
    must_refuse: bool
    http_status: int
    state: str | None
    outcome: str
    latency_seconds: float
    refusal_correct: bool
    retrieved: list[dict[str, Any]] = field(default_factory=list)
    gold_rank: int | None = None
    gold_recall_at_k: float | None = None
    top1_similarity: float | None = None
    gold_best_similarity: float | None = None
    # Chunks appended by article reference (not ranked), and whether one is a gold article.
    cross_article_count: int = 0
    cross_article_gold: bool | None = None
    cited: list[list[str]] = field(default_factory=list)
    citation_precision: float | None = None
    citation_recall: float | None = None
    expected_phrase_hits: list[bool] = field(default_factory=list)
    expected_phrase_all: bool | None = None
    answer: str = ""
    request_id: str | None = None
    # From answer_audit, joined on request_id (the API response does not expose it).
    generation_attempts: int | None = None
    # From answer_audit as well: what the retrieval step recorded (suppression rule and
    # whether it fired, the context references) and the citations that passed verification.
    # None when there is no request_id or no audit row.
    audit: dict[str, Any] | None = None
    detail: Any = None


def _fail(line: int, message: str) -> DatasetError:
    return DatasetError(f"dataset line {line}: {message}")


def parse_item(raw: object, line: int) -> Item:
    if not isinstance(raw, dict):
        raise _fail(line, "each line must be a JSON object")
    missing = [name for name in REQUIRED_FIELDS if name not in raw]
    if missing:
        raise _fail(line, f"missing field(s): {', '.join(missing)}")
    item_id, question, must_refuse = raw["id"], raw["q"], raw["must_refuse"]
    if not isinstance(item_id, str) or not item_id.strip():
        raise _fail(line, "id must be a non-empty string")
    if not isinstance(question, str) or not question.strip():
        raise _fail(line, "q must be a non-empty string")
    if not isinstance(must_refuse, bool):
        raise _fail(line, "must_refuse must be true or false")
    try:
        as_of = date.fromisoformat(raw["as_of"])
    except (TypeError, ValueError) as error:
        raise _fail(line, f"as_of must be an ISO date: {raw['as_of']!r}") from error

    gold_raw, phrases_raw = raw["gold_citations"], raw["expected_phrases"]
    if not isinstance(gold_raw, list):
        raise _fail(line, "gold_citations must be a list")
    gold: list[Citation] = []
    for entry in gold_raw:
        if isinstance(entry, dict):
            law_name, article_no = entry.get("law_name"), entry.get("article_no")
        elif isinstance(entry, list) and len(entry) == 2:
            law_name, article_no = entry
        else:
            raise _fail(line, f"gold citation must be {{law_name, article_no}}: {entry!r}")
        if not isinstance(law_name, str) or not law_name.strip():
            raise _fail(line, f"gold citation law_name must be a non-empty string: {entry!r}")
        if not isinstance(article_no, str) or not re.fullmatch(r"\d+(-\d+)?", article_no):
            raise _fail(line, f"gold citation article_no must look like '26' or '76-2': {entry!r}")
        gold.append((law_name.strip(), article_no))
    if len(set(gold)) != len(gold):
        raise _fail(line, "gold_citations contains duplicates")
    if not isinstance(phrases_raw, list) or not all(
        isinstance(phrase, str) and phrase.strip() for phrase in phrases_raw
    ):
        raise _fail(line, "expected_phrases must be a list of non-empty strings")

    if must_refuse and (gold or phrases_raw):
        raise _fail(line, "must_refuse items cannot have gold_citations or expected_phrases")
    if not must_refuse and not gold:
        raise _fail(line, "answerable items need at least one gold citation")
    return Item(item_id, question, as_of, tuple(gold), tuple(phrases_raw), must_refuse)


def load_dataset(path: Path) -> list[Item]:
    if not path.is_file():
        raise DatasetError(f"dataset not found: {path}")
    items: list[Item] = []
    for line_no, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not text.strip():
            continue
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as error:
            raise _fail(line_no, f"invalid JSON ({error.msg})") from error
        items.append(parse_item(raw, line_no))
    if not items:
        raise DatasetError(f"dataset is empty: {path}")
    seen: set[str] = set()
    for item in items:
        if item.id in seen:
            raise DatasetError(f"duplicate id: {item.id}")
        seen.add(item.id)
    return items


def select_items(items: list[Item], ids: list[str]) -> list[Item]:
    wanted = [value.strip() for value in ids if value.strip()]
    known = {item.id for item in items}
    missing = [value for value in wanted if value not in known]
    if not wanted or missing:
        raise DatasetError(f"unknown item ids: {missing or ids}")
    return [item for item in items if item.id in set(wanted)]


def validate_against_corpus(
    items: Iterable[Item],
    articles_in_force: Callable[[date], set[Citation]],
) -> None:
    """Fail when a gold citation does not exist in the searchable corpus at its as_of date."""
    problems: list[str] = []
    cache: dict[date, set[Citation]] = {}
    for item in items:
        if item.must_refuse:
            continue
        if item.as_of not in cache:
            cache[item.as_of] = articles_in_force(item.as_of)
        available = cache[item.as_of]
        if not available:
            problems.append(f"{item.id}: no searchable law version at as_of {item.as_of}")
            continue
        problems.extend(
            f"{item.id}: gold citation {law} 제{article}조 is not in the corpus at {item.as_of}"
            for law, article in item.gold
            if (law, article) not in available
        )
    if problems:
        raise DatasetError("invalid gold citations:\n  " + "\n  ".join(problems))


def _squash(value: str) -> str:
    return re.sub(r"\s+", "", value)


def classify(http_status: int, state: str | None) -> str:
    if 400 <= http_status < 500:
        return REJECTED
    if http_status != 200:
        return ERROR
    if state == "ok":
        return ANSWERED
    if state in REFUSAL_STATES:
        return REFUSED
    return ERROR


def score_item(item: Item, http_status: int, body: Any, latency_seconds: float) -> ItemResult:
    payload: dict[str, Any] = body if isinstance(body, dict) else {}
    state = payload.get("state") if http_status == 200 else None
    outcome = classify(http_status, state)
    # A must_refuse question is handled correctly when no answer is produced; an answerable
    # one only when an answer is. Server errors are never correct.
    refusal_correct = outcome != ERROR and item.must_refuse == (outcome != ANSWERED)
    result = ItemResult(
        id=item.id,
        must_refuse=item.must_refuse,
        http_status=http_status,
        state=state,
        outcome=outcome,
        latency_seconds=round(latency_seconds, 3),
        refusal_correct=refusal_correct,
        answer=str(payload.get("answer", "")),
        request_id=payload.get("request_id"),
        detail=payload.get("detail") if http_status != 200 else None,
    )
    retrieved = payload.get("retrieved") or []
    result.retrieved = [
        {
            "law_name": entry.get("law_name"),
            "article_no": entry.get("article_no"),
            "paragraph_no": entry.get("paragraph_no"),
            "version_id": entry.get("version_id"),
            "similarity": entry.get("similarity"),
            "origin": entry.get("retrieval_origin", "dense"),
        }
        for entry in retrieved
    ]
    # Rank and similarity metrics describe vector search only. Chunks added by reference
    # have no similarity and are counted separately below.
    added = [entry for entry in retrieved if entry.get("retrieval_origin") == "cross_article"]
    retrieved = [entry for entry in retrieved if entry.get("retrieval_origin") != "cross_article"]
    result.cross_article_count = len(added)
    if retrieved:
        result.top1_similarity = float(retrieved[0]["similarity"])
    if item.must_refuse:
        return result

    gold = set(item.gold)
    result.cross_article_gold = any(
        (entry.get("law_name"), entry.get("article_no")) in gold for entry in added
    )
    ranked = [(entry.get("law_name"), entry.get("article_no")) for entry in retrieved]
    gold_positions = [index for index, key in enumerate(ranked, start=1) if key in gold]
    result.gold_rank = gold_positions[0] if gold_positions else None
    result.gold_recall_at_k = len(gold & set(ranked)) / len(gold)
    gold_similarities = [
        float(entry["similarity"])
        for entry, key in zip(retrieved, ranked, strict=True)
        if key in gold
    ]
    result.gold_best_similarity = max(gold_similarities) if gold_similarities else None

    cited = {
        (entry.get("law_name"), entry.get("article_no")) for entry in payload.get("citations") or []
    }
    result.cited = sorted([str(law), str(article)] for law, article in cited)
    # Precision is undefined without citations; recall is 0 when nothing correct was cited.
    result.citation_precision = len(cited & gold) / len(cited) if cited else None
    result.citation_recall = len(cited & gold) / len(gold)

    answer = _squash(result.answer) if outcome == ANSWERED else ""
    result.expected_phrase_hits = [_squash(phrase) in answer for phrase in item.expected_phrases]
    result.expected_phrase_all = all(result.expected_phrase_hits) if item.expected_phrases else None
    return result


def _mean(values: Iterable[float | bool | None]) -> float | None:
    kept = [float(value) for value in values if value is not None]
    return round(float(np.mean(kept)), 4) if kept else None


def _count(values: Iterable[object]) -> int:
    return sum(1 for value in values if value is not None)


def aggregate(results: list[ItemResult], k: int) -> dict[str, Any]:
    answerable = [result for result in results if not result.must_refuse]
    refuse = [result for result in results if result.must_refuse]
    outcomes = {
        name: sum(1 for result in results if result.outcome == name)
        for name in (ANSWERED, REFUSED, REJECTED, ERROR)
    }
    hit_at = {
        f"hit@{cutoff}": _mean(
            result.gold_rank is not None and result.gold_rank <= cutoff for result in answerable
        )
        for cutoff in RANK_CUTOFFS
        if cutoff <= k
    }
    latencies = np.array([result.latency_seconds for result in results], dtype=float)
    return {
        "n_items": len(results),
        "n_answerable": len(answerable),
        "n_must_refuse": len(refuse),
        "outcomes": outcomes,
        "states": _tally(result.state or f"http_{result.http_status}" for result in results),
        "retrieval": {
            "k": k,
            **hit_at,
            "gold_recall@k": _mean(result.gold_recall_at_k for result in answerable),
            "mean_reciprocal_rank": _mean(
                (1 / result.gold_rank) if result.gold_rank else 0.0 for result in answerable
            ),
        },
        # Chunks appended by article reference. They are outside every rank metric above.
        "cross_article": {
            "added_ids": [result.id for result in results if result.cross_article_count],
            "gold_added_ids": [result.id for result in results if result.cross_article_gold],
        },
        "citation": {
            "precision": _mean(result.citation_precision for result in answerable),
            "precision_n": _count(result.citation_precision for result in answerable),
            "recall": _mean(result.citation_recall for result in answerable),
            "recall_n": len(answerable),
        },
        "expected_phrase": {
            "all_phrases_hit": _mean(result.expected_phrase_all for result in answerable),
            "n": _count(result.expected_phrase_all for result in answerable),
            "phrase_level_hit": _mean(
                hit for result in answerable for hit in result.expected_phrase_hits
            ),
        },
        "refusal": {
            "accuracy": _mean(result.refusal_correct for result in results),
            "answerable_answered": _mean(result.outcome == ANSWERED for result in answerable),
            "must_refuse_not_answered": _mean(
                result.outcome in (REFUSED, REJECTED) for result in refuse
            ),
            "wrongly_refused_ids": [
                result.id for result in answerable if result.outcome != ANSWERED
            ],
            "wrongly_answered_ids": [result.id for result in refuse if result.outcome == ANSWERED],
        },
        "generation": {
            "recorded_n": _count(result.generation_attempts for result in results),
            "regenerated_ids": [
                result.id for result in results if (result.generation_attempts or 0) > 1
            ],
        },
        "latency_seconds": {
            "mean": round(float(latencies.mean()), 3),
            "p50": round(float(np.percentile(latencies, 50)), 3),
            "p95": round(float(np.percentile(latencies, 95)), 3),
            "max": round(float(latencies.max()), 3),
        },
    }


def _tally(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def threshold_table(results: list[ItemResult]) -> list[dict[str, Any]]:
    """What each SIMILARITY_THRESHOLD candidate would keep or block, from measured scores.

    Only requests that reached retrieval count: rejected requests and out-of-coverage dates
    return no similarity. Nothing here applies a threshold; the run itself uses the configured one.
    """
    answerable = [r for r in results if not r.must_refuse and r.top1_similarity is not None]
    refuse = [r for r in results if r.must_refuse and r.top1_similarity is not None]
    rows: list[dict[str, Any]] = []
    for threshold in THRESHOLD_CANDIDATES:
        rows.append(
            {
                "threshold": threshold,
                "answerable_with_top1_kept": _mean(
                    (r.top1_similarity or 0.0) >= threshold for r in answerable
                ),
                "answerable_with_gold_kept": _mean(
                    r.gold_best_similarity is not None and r.gold_best_similarity >= threshold
                    for r in answerable
                ),
                "must_refuse_fully_blocked": _mean(
                    (r.top1_similarity or 0.0) < threshold for r in refuse
                ),
            }
        )
    return rows


def similarity_summary(results: list[ItemResult]) -> dict[str, Any]:
    def describe(values: list[float]) -> dict[str, Any]:
        if not values:
            return {"n": 0}
        array = np.array(values, dtype=float)
        return {
            "n": len(values),
            "min": round(float(array.min()), 4),
            "median": round(float(np.median(array)), 4),
            "max": round(float(array.max()), 4),
        }

    return {
        "answerable_top1": describe(
            [r.top1_similarity for r in results if not r.must_refuse and r.top1_similarity]
        ),
        "answerable_gold_best": describe(
            [r.gold_best_similarity for r in results if r.gold_best_similarity is not None]
        ),
        "must_refuse_top1": describe(
            [r.top1_similarity for r in results if r.must_refuse and r.top1_similarity]
        ),
    }


def _command_output(command: list[str]) -> str | None:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip() or None


def collect_environment(dataset_path: Path, k: int) -> dict[str, Any]:
    """Record what the numbers were measured on. Imports the app lazily (needs DB settings)."""
    import httpx
    from sqlalchemy import create_engine, text

    from labor_ai.core.config import Settings
    from labor_ai.embedding.ollama_bge_m3 import model_version_from_settings
    from labor_ai.generate.prompt import Prompter

    settings = Settings()
    environment: dict[str, Any] = {
        "git_commit": _command_output(["git", "rev-parse", "HEAD"]),
        "git_dirty": bool(_command_output(["git", "status", "--porcelain"])),
        "gpu": _command_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"]
        ),
        "dataset": {
            "path": str(dataset_path),
            "sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
        },
        "request": {"k": k},
        "settings": {
            "llm_model": settings.llm_model,
            "llm_num_ctx": settings.llm_num_ctx,
            "llm_max_output_tokens": settings.llm_max_output_tokens,
            "llm_temperature": settings.llm_temperature,
            "llm_tokenizer": f"{settings.llm_tokenizer_model}@{settings.llm_tokenizer_revision}",
            "context_seed_chunks": settings.context_seed_chunks,
            "query_embedding_keep_alive": settings.query_embedding_keep_alive,
            "context_max_chunks": settings.context_max_chunks,
            "similarity_threshold": settings.similarity_threshold,
            "cross_article_evidence_enabled": settings.cross_article_evidence_enabled,
            "cross_article_max_articles": settings.cross_article_max_articles,
            "cross_article_suppression": settings.cross_article_suppression,
            "embedder_model_version": model_version_from_settings(
                settings, settings.tokenizer_revision
            ),
        },
        "system_prompt_sha256": hashlib.sha256(Prompter.system_prompt.encode()).hexdigest(),
    }
    base_url = settings.ollama_url.rstrip("/")
    try:
        environment["ollama_version"] = httpx.get(f"{base_url}/api/version", timeout=5).json()[
            "version"
        ]
        models = httpx.get(f"{base_url}/api/tags", timeout=5).json().get("models", [])
        environment["ollama_models"] = {
            model["name"]: model.get("digest", "")[:12]
            for model in models
            if model.get("name") in {settings.llm_model, "bge-m3:latest"}
        }
    except (httpx.HTTPError, KeyError, ValueError) as error:
        environment["ollama_error"] = type(error).__name__
    engine = create_engine(settings.database_url)
    with engine.connect() as connection:
        environment["postgres_version"] = connection.execute(text("SHOW server_version")).scalar()
        environment["pgvector_version"] = connection.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        environment["ready_versions"] = [
            {
                "law_name": row.law_name_kr,
                "version_id": row.id,
                "effective_date": row.effective_date.isoformat(),
                "end_date": row.end_date.isoformat() if row.end_date else None,
                "active_chunks": row.chunks,
            }
            for row in connection.execute(
                text(
                    """
                    SELECT d.law_name_kr, v.id, v.effective_date, v.end_date,
                           count(ce.chunk_id) AS chunks
                    FROM document_version v
                    JOIN legal_document d ON d.id = v.document_id
                    JOIN chunk c ON c.version_id = v.id
                    JOIN chunk_embedding ce ON ce.chunk_id = c.id AND ce.active
                    WHERE v.index_state = 'ready'
                    GROUP BY d.law_name_kr, v.id
                    ORDER BY d.law_name_kr, v.effective_date
                    """
                )
            )
        ]
    engine.dispose()
    return environment


def corpus_lookup() -> Callable[[date], set[Citation]]:
    from sqlalchemy import create_engine, text

    from labor_ai.core.config import Settings

    engine = create_engine(Settings().database_url)

    def articles_in_force(as_of: date) -> set[Citation]:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT DISTINCT d.law_name_kr, p.article_no
                    FROM provision p
                    JOIN document_version v ON v.id = p.version_id
                    JOIN legal_document d ON d.id = v.document_id
                    WHERE v.index_state = 'ready'
                      AND v.effective_date <= :as_of
                      AND (v.end_date IS NULL OR v.end_date > :as_of)
                    """
                ),
                {"as_of": as_of},
            )
            return {(row.law_name_kr, row.article_no) for row in rows}

    return articles_in_force


def run_queries(
    items: list[Item],
    k: int,
    repeats: int = 1,
    progress: bool = True,
) -> list[list[ItemResult]]:
    """Send every item to /query `repeats` times; return the attempts of each item in order."""
    from fastapi.testclient import TestClient

    from labor_ai.main import app

    attempts: list[list[ItemResult]] = []
    with TestClient(app) as client:
        for index, item in enumerate(items, start=1):
            item_attempts: list[ItemResult] = []
            for attempt in range(1, repeats + 1):
                started = time.perf_counter()
                response = client.post(
                    "/query",
                    json={"q": item.q, "as_of": item.as_of.isoformat(), "k": k},
                )
                elapsed = time.perf_counter() - started
                try:
                    body: Any = response.json()
                except ValueError:
                    body = {}
                result = score_item(item, response.status_code, body, elapsed)
                item_attempts.append(result)
                if progress:
                    mark = "ok " if result.refusal_correct else "MISS"
                    suffix = f" attempt={attempt}/{repeats}" if repeats > 1 else ""
                    print(
                        f"[{index:>3}/{len(items)}] {mark} {item.id} "
                        f"http={result.http_status} state={result.state} {elapsed:.1f}s{suffix}",
                        file=sys.stderr,
                    )
            attempts.append(item_attempts)
    return attempts


def repeat_summary(attempts: list[list[ItemResult]]) -> dict[str, Any]:
    """Per-item distribution over repeated attempts.

    Reported next to the single-run metrics, never folded into them: the numbers describe
    how much one question varies between generations, not a pass/fail result.
    """
    items: dict[str, Any] = {}
    for item_attempts in attempts:
        first = item_attempts[0]
        items[first.id] = {
            "must_refuse": first.must_refuse,
            "n": len(item_attempts),
            "outcomes": _tally(result.outcome for result in item_attempts),
            "states": _tally(
                result.state or f"http_{result.http_status}" for result in item_attempts
            ),
            "refusal_accuracy": _mean(result.refusal_correct for result in item_attempts),
            "expected_phrase_all": _tally(
                str(result.expected_phrase_all) for result in item_attempts
            ),
            "citation_recall_mean": _mean(result.citation_recall for result in item_attempts),
            "regenerated_n": _count(
                True for result in item_attempts if (result.generation_attempts or 0) > 1
            ),
            "attempts": [
                {
                    "attempt": number,
                    "request_id": result.request_id,
                    "http_status": result.http_status,
                    "state": result.state,
                    "outcome": result.outcome,
                    "refusal_correct": result.refusal_correct,
                    "expected_phrase_hits": result.expected_phrase_hits,
                    "cited": result.cited,
                    "retrieved": result.retrieved,
                    "audit": result.audit,
                    "generation_attempts": result.generation_attempts,
                    "latency_seconds": result.latency_seconds,
                    "answer": result.answer,
                }
                for number, result in enumerate(item_attempts, start=1)
            ],
        }
    return {"n": len(attempts[0]) if attempts else 0, "items": items}


def attach_generation_attempts(
    results: list[ItemResult],
    lookup: Callable[[list[str]], dict[str, int | None]],
) -> None:
    """Copy answer_audit.generation_attempts onto each result that has a request_id.

    Results without a request_id (HTTP 4xx before the service ran) or without an audit row
    stay None; nothing is inferred from the answer text.
    """
    request_ids = [result.request_id for result in results if result.request_id]
    attempts = lookup(request_ids) if request_ids else {}
    for result in results:
        if result.request_id:
            result.generation_attempts = attempts.get(result.request_id)


def audit_attempts_lookup() -> Callable[[list[str]], dict[str, int | None]]:
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from labor_ai.core.config import Settings
    from labor_ai.db.models import AnswerAudit

    engine = create_engine(Settings().database_url)

    def lookup(request_ids: list[str]) -> dict[str, int | None]:
        with Session(engine) as session:
            rows = session.execute(
                select(AnswerAudit.request_id, AnswerAudit.generation_attempts).where(
                    AnswerAudit.request_id.in_(request_ids)
                )
            ).all()
        return {request_id: attempts for request_id, attempts in rows}

    return lookup


def _reference(entry: dict[str, Any]) -> dict[str, Any]:
    keys = ("law_name", "article_no", "paragraph_no", "version_id", "chunk_id")
    return {key: entry.get(key) for key in keys}


def audit_details(
    retrieval_params: dict[str, Any],
    retrieved_refs: list[dict[str, Any]],
    citations_resolved: list[dict[str, Any]],
    titles: dict[tuple[int, str], str | None] | None = None,
) -> dict[str, Any]:
    """The part of one answer_audit row that a run keeps next to an attempt.

    titles: article title by (version_id, article_no). With it every reference carries the
    title of its article, so a penalty article can be told apart from the run file alone.
    """

    def title(entry: dict[str, Any]) -> dict[str, Any]:
        if titles is None:
            return {}
        return {"title": titles.get((entry.get("version_id"), entry.get("article_no")))}

    return {
        # Absent on rows written before the setting existed: the rule was "current".
        "cross_article_suppression": retrieval_params.get("cross_article_suppression"),
        "cross_article_triggered": retrieval_params.get("cross_article_triggered"),
        "cross_article_suppressed": retrieval_params.get("cross_article_suppressed"),
        "cross_article_added": retrieval_params.get("cross_article_added"),
        "cross_article_dropped_count": retrieval_params.get("cross_article_dropped_count"),
        "retrieved_refs": [
            {
                **_reference(entry),
                **title(entry),
                "similarity": entry.get("similarity"),
                "origin": entry.get("retrieval_origin", "dense"),
                "cross_article_from": entry.get("cross_article_from"),
            }
            for entry in retrieved_refs
        ],
        "citations_resolved": [
            {"label": entry.get("label"), **_reference(entry), **title(entry)}
            for entry in citations_resolved
        ],
    }


def attach_audit_details(
    results: list[ItemResult],
    lookup: Callable[[list[str]], dict[str, dict[str, Any]]],
) -> None:
    """Copy the retrieval record and resolved citations of each audited result onto it."""
    request_ids = [result.request_id for result in results if result.request_id]
    details = lookup(request_ids) if request_ids else {}
    for result in results:
        if result.request_id:
            result.audit = details.get(result.request_id)


def audit_details_lookup() -> Callable[[list[str]], dict[str, dict[str, Any]]]:
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from labor_ai.core.config import Settings
    from labor_ai.db.models import AnswerAudit, Provision

    engine = create_engine(Settings().database_url)

    def lookup(request_ids: list[str]) -> dict[str, dict[str, Any]]:
        with Session(engine) as session:
            rows = session.execute(
                select(
                    AnswerAudit.request_id,
                    AnswerAudit.retrieval_params,
                    AnswerAudit.retrieved_refs,
                    AnswerAudit.citations_resolved,
                ).where(AnswerAudit.request_id.in_(request_ids))
            ).all()
            version_ids = {
                entry.get("version_id")
                for _, _, refs, citations in rows
                for entry in [*refs, *citations]
                if entry.get("version_id") is not None
            }
            titles: dict[tuple[int, str], str | None] = {}
            if version_ids:
                for version_id, article_no, title in session.execute(
                    select(Provision.version_id, Provision.article_no, Provision.title).where(
                        Provision.version_id.in_(version_ids)
                    )
                ):
                    key = (version_id, article_no)
                    titles[key] = titles.get(key) or title
        return {
            request_id: audit_details(params, refs, citations, titles)
            for request_id, params, refs, citations in rows
        }

    return lookup


def build_report(
    items: list[Item],
    results: list[ItemResult],
    environment: dict[str, Any],
    k: int,
    started_at: datetime,
    attempts: list[list[ItemResult]] | None = None,
) -> dict[str, Any]:
    """Build the run report. `results` is the first attempt of each item.

    With repeated attempts the single-run fields keep describing the first attempt and the
    distribution goes into the separate "repeats" field.
    """
    report = {
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "environment": environment,
        "metrics": aggregate(results, k),
        "similarity": similarity_summary(results),
        "threshold_candidates": threshold_table(results),
        "items": [
            {"q": item.q, "as_of": item.as_of.isoformat(), **asdict(result)}
            for item, result in zip(items, results, strict=True)
        ],
    }
    if attempts is not None and attempts and len(attempts[0]) > 1:
        report["repeats"] = repeat_summary(attempts)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--k", type=int, default=10, help="retrieval depth sent to /query (1-50)")
    parser.add_argument("--out-dir", type=Path, default=Path("eval/runs"))
    parser.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="times each question is sent; above 1 adds a per-item distribution (default 1)",
    )
    parser.add_argument(
        "--ids",
        default=None,
        help="comma-separated item ids to run instead of the whole dataset",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="output file instead of <out-dir>/<timestamp>.json; an existing file is kept",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.k <= 50:
        parser.error("--k must be between 1 and 50")
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    if args.out is not None and args.out.exists():
        print(f"error: {args.out} already exists", file=sys.stderr)
        return 2

    try:
        items = load_dataset(args.dataset)
        if args.ids is not None:
            items = select_items(items, args.ids.split(","))
        validate_against_corpus(items, corpus_lookup())
    except DatasetError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    started_at = datetime.now(UTC)
    environment = collect_environment(args.dataset, args.k)
    environment["run"] = {"repeats": args.repeats, "ids": [item.id for item in items]}
    attempts = run_queries(items, args.k, args.repeats)
    attach_generation_attempts(
        [result for item_attempts in attempts for result in item_attempts],
        audit_attempts_lookup(),
    )
    attach_audit_details(
        [result for item_attempts in attempts for result in item_attempts],
        audit_details_lookup(),
    )
    results = [item_attempts[0] for item_attempts in attempts]
    report = build_report(items, results, environment, args.k, started_at, attempts)

    out_path = args.out or args.out_dir / f"{started_at.strftime('%Y%m%dT%H%M%SZ')}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))
    print(f"saved: {out_path}")
    if report["metrics"]["outcomes"][ERROR]:
        print("error: some requests failed with a server error (see items)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
