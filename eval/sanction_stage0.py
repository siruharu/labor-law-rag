"""Search-only comparison of the cross-article suppression rules.

Usage:
    python eval/sanction_stage0.py --out docs/evaluation/<name>.json
    python eval/sanction_stage0.py --dataset eval/dataset.jsonl --out docs/evaluation/<name>.json

No answer is generated: every question is embedded (one call to the embedding model) and
searched once, and the suppression rules ("current", "narrow", "none", "per_seed") are
applied to that one dense result. The rules therefore see exactly the same seeds.

Without --dataset the questions are built from the index: for every article that a penalty
article of the same statute refers to by number, "<statute>의 <title> 규정을 위반하면 어떤
처벌을 받나요?" and the same question without the statute name. Their gold articles are the
penalty articles that refer to the conduct article. With --dataset the questions and gold
citations of the evaluation set are used instead.

The script only reads the database. It refuses to overwrite an existing output file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

MODES = ("current", "narrow", "none", "per_seed")
# Far above any real number of candidates: shows what "none" would attach without the cap.
UNCAPPED = 1000
GENERATED_AS_OF = date(2026, 12, 12)
EMBED_BATCH = 16

# How one rule leaves one question, judged on references only.
NOT_TRIGGERED = "not_triggered"  # the wording does not ask about a sanction
GOLD_IN_SEED = "gold_in_seed"  # vector search already put a gold article among the seeds
GOLD_ADDED = "gold_added"  # a gold article is attached by reference
GOLD_LOST = "gold_lost_by_suppression"  # suppressed, and "none" would attach a gold article
SUPPRESSED_NO_LOSS = "suppressed_no_gold_lost"  # suppressed, "none" attaches no gold either
NO_GOLD = "no_gold_reachable"  # not suppressed, and nothing attached is gold

Ref = tuple[str, str]


def build_questions(
    articles: Iterable[tuple[str, str, str | None, str]],
    is_sanction_title: Callable[[str | None], bool],
    referenced_articles: Callable[[str], set[str]],
) -> list[dict[str, Any]]:
    """Two questions per conduct article that a penalty article of its statute refers to.

    articles: (law_name, article_no, title, text) per stored provision, in a stable order.
    Provisions of one article are read together.
    """
    merged: dict[Ref, dict[str, Any]] = {}
    for law, article_no, title, text in articles:
        entry = merged.setdefault((law, article_no), {"title": title, "text": ""})
        entry["title"] = entry["title"] or title
        entry["text"] += " " + text
    penalties: dict[Ref, set[str]] = {}
    for (law, article_no), entry in merged.items():
        if not is_sanction_title(entry["title"]):
            continue
        for target in referenced_articles(entry["text"]):
            if target != article_no and (law, target) in merged:
                penalties.setdefault((law, target), set()).add(article_no)
    questions: list[dict[str, Any]] = []
    for (law, article_no), referring in sorted(penalties.items()):
        title = merged[(law, article_no)]["title"]
        if not title or is_sanction_title(title):
            continue
        for named in (True, False):
            prefix = f"{law}의 " if named else ""
            questions.append(
                {
                    "id": f"{law}/{article_no}/{'named' if named else 'unnamed'}",
                    "question": f"{prefix}{title} 규정을 위반하면 어떤 처벌을 받나요?",
                    "as_of": GENERATED_AS_OF.isoformat(),
                    "named": named,
                    "law": law,
                    "conduct_article": article_no,
                    "title": title,
                    "gold": [[law, penalty] for penalty in sorted(referring)],
                }
            )
    return questions


def classify(
    triggered: bool,
    gold: set[Ref],
    seed: Sequence[Ref],
    suppressed: bool,
    added: Sequence[Ref],
    added_without_suppression: Sequence[Ref],
) -> str:
    if not triggered:
        return NOT_TRIGGERED
    if gold & set(seed):
        return GOLD_IN_SEED
    if suppressed:
        return GOLD_LOST if gold & set(added_without_suppression) else SUPPRESSED_NO_LOSS
    return GOLD_ADDED if gold & set(added) else NO_GOLD


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts per rule. `named` is None for questions that do not carry that label."""
    groups: dict[str, list[dict[str, Any]]] = {"all": records}
    if any(record.get("named") is not None for record in records):
        groups["named"] = [record for record in records if record.get("named") is True]
        groups["unnamed"] = [record for record in records if record.get("named") is False]
    summary: dict[str, Any] = {}
    for name, group in groups.items():
        summary[name] = {"n": len(group)}
        for mode in MODES:
            variants = [record["variants"][mode] for record in group]
            summary[name][mode] = {
                "classes": dict(sorted(Counter(v["class"] for v in variants).items())),
                "suppressed": sum(1 for v in variants if v["suppressed"]),
                "questions_with_added": sum(1 for v in variants if v["added"]),
                # Attached articles that are not gold: for the generated questions these are
                # penalty articles for other conduct.
                "questions_with_added_non_gold": sum(1 for v in variants if v["added_non_gold"]),
                "added_non_gold_total": sum(len(v["added_non_gold"]) for v in variants),
            }
    summary["differs_from_current"] = {
        mode: [
            record["id"]
            for record in records
            if record["variants"][mode]["added"] != record["variants"]["current"]["added"]
        ]
        for mode in MODES
        if mode != "current"
    }
    # A rule may only leave candidates out. What it attaches is compared with the candidates
    # of "none" before the cap: skipping a seed can let in an article that the cap cut.
    summary["added_outside_none_candidates"] = {
        mode: [
            record["id"]
            for record in records
            if not {tuple(ref) for ref in record["variants"][mode]["added"]}
            <= {tuple(ref) for ref in record["none_candidates"]}
        ]
        for mode in MODES
    }
    return summary


def _command_output(command: list[str]) -> str | None:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip() or None


def _dataset_questions(path: Path) -> list[dict[str, Any]]:
    questions = []
    for line in path.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        questions.append(
            {
                "id": row["id"],
                "question": row["q"],
                "as_of": row["as_of"],
                "named": None,
                "must_refuse": row["must_refuse"],
                "gold": [[c["law_name"], c["article_no"]] for c in row["gold_citations"]],
            }
        )
    return questions


def measure(dataset: Path | None, k: int) -> dict[str, Any]:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    from labor_ai.core.config import Settings
    from labor_ai.embedding.index_service import get_token_counter
    from labor_ai.embedding.ollama_bge_m3 import OllamaBgeM3Embedder, model_version_from_settings
    from labor_ai.query.coverage import search_scope
    from labor_ai.query.intent import asks_about_sanction
    from labor_ai.retrieve.pgvector import Retriever, is_sanction_title, referenced_articles

    settings = Settings()
    model_version = model_version_from_settings(settings, settings.tokenizer_revision)
    engine = create_engine(settings.database_url)
    started_at = datetime.now(UTC)
    if dataset is None:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT d.law_name_kr, p.article_no, p.title, p.text
                    FROM provision p
                    JOIN document_version v ON v.id = p.version_id
                    JOIN legal_document d ON d.id = v.document_id
                    WHERE v.index_state = 'ready'
                      AND v.effective_date <= :as_of
                      AND (v.end_date IS NULL OR v.end_date > :as_of)
                    ORDER BY d.law_name_kr, p.id
                    """
                ),
                {"as_of": GENERATED_AS_OF},
            ).all()
        questions = build_questions(
            [(row[0], row[1], row[2], row[3]) for row in rows],
            is_sanction_title,
            referenced_articles,
        )
    else:
        questions = _dataset_questions(dataset)

    embedder = OllamaBgeM3Embedder(
        settings,
        get_token_counter(settings.tokenizer_model, settings.tokenizer_revision),
        model_version=model_version,
        keep_alive=settings.query_embedding_keep_alive,
    )
    vectors: list[list[float]] = []
    for start in range(0, len(questions), EMBED_BATCH):
        batch = embedder.embed([q["question"] for q in questions[start : start + EMBED_BATCH]])
        vectors.extend([float(value) for value in vector] for vector in batch.vectors)
        print(f"embedded {len(vectors)}/{len(questions)}", file=sys.stderr)

    enabled = settings.cross_article_evidence_enabled and settings.cross_article_max_articles > 0
    records: list[dict[str, Any]] = []
    with Session(engine) as session:
        retriever = Retriever(session, settings, model_version)
        uncapped = Retriever(
            session,
            settings.model_copy(update={"cross_article_max_articles": UNCAPPED}),
            model_version,
        )
        for question, vector in zip(questions, vectors, strict=True):
            # The same decisions QueryService.run makes before retrieval.
            scope = search_scope(question["question"])
            triggered = enabled and asks_about_sanction(question["question"])
            options: dict[str, Any] = {"law_names": scope} if scope else {}
            outcome = retriever.search(vector, date.fromisoformat(question["as_of"]), k, **options)
            dense = outcome.results
            seed = [
                (item.law_name, item.article_no) for item in dense[: settings.context_seed_chunks]
            ]
            gold = {(law, article) for law, article in question["gold"]}
            by_mode = {
                mode: retriever.sanction_chunks(dense, mode) if triggered and dense else None
                for mode in MODES
            }
            unsuppressed = [
                (item.law_name, item.article_no) for item in (by_mode["none"] or ([],))[0]
            ]
            none_candidates = (
                [
                    (item.law_name, item.article_no)
                    for item in uncapped.sanction_chunks(dense, "none")[0]
                ]
                if triggered and dense
                else []
            )
            variants: dict[str, Any] = {}
            for mode in MODES:
                chunks, dropped, suppressed = by_mode[mode] or ([], 0, False)
                added = [(item.law_name, item.article_no) for item in chunks]
                variants[mode] = {
                    "suppressed": suppressed,
                    "added": added,
                    "added_from": [
                        item.referenced_from[1] if item.referenced_from else None for item in chunks
                    ],
                    "dropped": dropped,
                    "added_non_gold": [ref for ref in added if ref not in gold],
                    "class": classify(triggered, gold, seed, suppressed, added, unsuppressed),
                }
            records.append(
                {
                    **question,
                    "sanction_trigger": triggered,
                    "scope": list(scope),
                    "law_scope_applied": list(outcome.law_scope),
                    "status": outcome.status,
                    "dense": [
                        {
                            "law_name": item.law_name,
                            "article_no": item.article_no,
                            "paragraph_no": item.paragraph_no,
                            "version_id": item.version_id,
                            "chunk_id": item.chunk_id,
                            "similarity": item.similarity,
                        }
                        for item in dense
                    ],
                    "seed": seed,
                    "gold_in_dense": sorted(
                        gold & {(item.law_name, item.article_no) for item in dense}
                    ),
                    "none_candidates": none_candidates,
                    "variants": variants,
                }
            )
    engine.dispose()
    environment = {
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "git_commit": _command_output(["git", "rev-parse", "HEAD"]),
        "git_dirty": bool(_command_output(["git", "status", "--porcelain"])),
        "source": "dataset" if dataset else "generated_from_index",
        "dataset": (
            {"path": str(dataset), "sha256": hashlib.sha256(dataset.read_bytes()).hexdigest()}
            if dataset
            else None
        ),
        "generated_as_of": None if dataset else GENERATED_AS_OF.isoformat(),
        "k": k,
        "context_seed_chunks": settings.context_seed_chunks,
        "cross_article_max_articles": settings.cross_article_max_articles,
        "cross_article_evidence_enabled": settings.cross_article_evidence_enabled,
        "similarity_threshold": settings.similarity_threshold,
        "embedder_model_version": model_version,
        "generation_calls": 0,
    }
    return {"environment": environment, "summary": summarize(records), "questions": records}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--dataset", type=Path, default=None)
    parser.add_argument("--k", type=int, default=10, help="retrieval depth (1-50)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 1 <= args.k <= 50:
        parser.error("--k must be between 1 and 50")
    if args.out.exists():
        print(f"error: {args.out} already exists", file=sys.stderr)
        return 2
    report = measure(args.dataset, args.k)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=1))
    print(f"saved: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
