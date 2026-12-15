"""Pick the Phase 15 generation sample from a search-only comparison file.

Usage:
    python eval/phase15_select_non_gold_sample.py \
        --stage0 eval/runs/phase14_stage0_generated.json \
        --out eval/runs/phase15_non_gold_sample.json \
        --dataset-out eval/runs/phase15_non_gold_sample.jsonl

Population: questions where the "per_seed" rule attaches an article that is not gold and the
"current" rule attaches none. The ids are sorted and SAMPLE_SIZE of them are taken at evenly
spaced positions, so the same input always gives the same sample.

The script reads one JSON file and writes two files. It refuses to overwrite either.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

SAMPLE_SIZE = 8


def population(questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Questions that get a non-gold article under "per_seed" and none under "current"."""
    found = [
        question
        for question in questions
        if question["variants"]["per_seed"]["added_non_gold"]
        and not question["variants"]["current"]["added_non_gold"]
    ]
    return sorted(found, key=lambda question: question["id"])


def spaced_positions(n: int, size: int) -> list[int]:
    """floor(i * n / size) for i < size; a repeated position moves to the next free one."""
    if n <= size:
        return list(range(n))
    positions: list[int] = []
    for i in range(size):
        position = i * n // size
        while position in positions:
            position += 1
        positions.append(position)
    return positions


def dataset_row(question: dict[str, Any]) -> dict[str, Any]:
    """The question as one row of an evaluation dataset (eval/run.py)."""
    return {
        "id": question["id"],
        "q": question["question"],
        "as_of": question["as_of"],
        "gold_citations": [
            {"law_name": law, "article_no": article} for law, article in question["gold"]
        ],
        "expected_phrases": [],
        "must_refuse": False,
    }


def select(report: dict[str, Any], size: int = SAMPLE_SIZE) -> dict[str, Any]:
    members = population(report["questions"])
    positions = spaced_positions(len(members), size)
    chosen = [members[position] for position in positions]
    return {
        "population_n": len(members),
        "population_ids": [question["id"] for question in members],
        "sample_size": size,
        "positions": positions,
        "selected_ids": [question["id"] for question in chosen],
        "selected": [
            {
                "id": question["id"],
                "question": question["question"],
                "gold": question["gold"],
                "per_seed_added": question["variants"]["per_seed"]["added"],
                "per_seed_added_non_gold": question["variants"]["per_seed"]["added_non_gold"],
                "current_added": question["variants"]["current"]["added"],
                "current_suppressed": question["variants"]["current"]["suppressed"],
            }
            for question in chosen
        ],
        "dataset": [dataset_row(question) for question in chosen],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--stage0", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dataset-out", type=Path, required=True)
    args = parser.parse_args(argv)
    for path in (args.out, args.dataset_out):
        if path.exists():
            print(f"error: {path} already exists", file=sys.stderr)
            return 2
    raw = args.stage0.read_bytes()
    result = select(json.loads(raw))
    result = {
        "input": {"path": str(args.stage0), "sha256": hashlib.sha256(raw).hexdigest()},
        **result,
    }
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    args.dataset_out.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in result["dataset"]),
        encoding="utf-8",
    )
    print(json.dumps(result["selected_ids"], ensure_ascii=False, indent=1))
    print(f"saved: {args.out}, {args.dataset_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
