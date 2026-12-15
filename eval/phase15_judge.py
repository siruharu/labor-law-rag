"""Judge the Phase 15 measurement against the criteria fixed before it was run.

Usage:
    python eval/phase15_judge.py \
        --fixed-current eval/runs/phase15_fixed_current.json \
        --fixed-per-seed eval/runs/phase15_fixed_per_seed.json \
        --sample-current eval/runs/phase15_sample_current.json \
        --sample-per-seed eval/runs/phase15_sample_per_seed.json \
        --stage0-dataset eval/runs/phase15_stage0_dataset.json \
        --stage0-generated eval/runs/phase15_stage0_generated.json \
        --sample eval/runs/phase15_non_gold_sample.json \
        --out eval/runs/phase15_judgement.json

The criteria are those of docs/plan/16_phase15_per_seed_apply_decision.md section 5. The
script reads JSON files only and estimates nothing: a missing record, a wrong number of
repeats or a reference without a title makes the verdict "insufficient".

Per question the evidence of the two rules is compared attempt by attempt. When it is the
same in every attempt the rule cannot have caused a difference in the answers, so the
generation comparisons (criteria 3-5) skip that question and it is listed under
"generation_variance" instead.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from labor_ai.retrieve.pgvector import is_sanction_title

REPEATS = 5
REINFORCED = "q041"
PROTECTED = ("q022", "q051", "q052", "q053", "q054")
RECOVERY = ("q056", "q057", "q058")
DEFERRED = "q055"  # generation not recovered in Phase 14: reported, not part of criterion 5
CONTROL = "q046"  # not a sanction question
FIXED_IDS = ("q022", "q041", "q046", "q051", "q052", "q053", "q054", "q055", *RECOVERY)

SAME = "evidence_same_all_attempts"
DIFFERS = "evidence_differs"
PASS, FAIL, INSUFFICIENT = "pass", "fail", "insufficient"

Ref = tuple[str, str]


class Insufficient(Exception):
    """The raw data cannot support a verdict."""


def _article(entry: dict[str, Any]) -> Ref:
    return (entry["law_name"], entry["article_no"])


def _sanction(entry: dict[str, Any], where: str) -> bool:
    if "title" not in entry:
        raise Insufficient(f"{where}: reference without a title")
    return is_sanction_title(entry["title"])


def attempt_view(attempt: dict[str, Any], gold: set[Ref], where: str) -> dict[str, Any]:
    """What one attempt shows, reduced to the values the criteria compare."""
    if attempt.get("outcome") not in ("answered", "refused"):
        raise Insufficient(f"{where}: outcome {attempt.get('outcome')!r}")
    audit = attempt.get("audit")
    if audit is None:
        raise Insufficient(f"{where}: no audit record")
    refs = audit["retrieved_refs"]
    if any(ref.get("chunk_id") is None or ref.get("version_id") is None for ref in refs):
        raise Insufficient(f"{where}: evidence reference without version_id or chunk_id")
    cited = audit["citations_resolved"]
    return {
        "rule": audit.get("cross_article_suppression"),
        "evidence": sorted((ref["version_id"], ref["article_no"], ref["chunk_id"]) for ref in refs),
        "dense": [ref["chunk_id"] for ref in refs if ref["origin"] == "dense"],
        "attached": sorted({_article(ref) for ref in refs if ref["origin"] != "dense"}),
        "evidence_has_gold": bool(gold & {_article(ref) for ref in refs}),
        "evidence_non_gold_sanction": sorted(
            {_article(ref) for ref in refs if _sanction(ref, where) and _article(ref) not in gold}
        ),
        "refused": attempt["outcome"] == "refused",
        "cited_gold": bool(gold & {_article(entry) for entry in cited}),
        # Counted per article, so two paragraphs of one article are one citation.
        "cited_non_gold_sanction": sorted(
            {
                _article(entry)
                for entry in cited
                if _sanction(entry, where) and _article(entry) not in gold
            }
        ),
    }


def _views(report: dict[str, Any], rule: str, question_id: str, gold: set[Ref]) -> list[Any]:
    items = report.get("repeats", {}).get("items", {})
    if question_id not in items:
        raise Insufficient(f"{rule}/{question_id}: not in the run")
    attempts = items[question_id]["attempts"]
    if len(attempts) != REPEATS:
        raise Insufficient(f"{rule}/{question_id}: {len(attempts)} attempts, expected {REPEATS}")
    views = [
        attempt_view(attempt, gold, f"{rule}/{question_id}/{number}")
        for number, attempt in enumerate(attempts, start=1)
    ]
    if any(view["rule"] != rule for view in views):
        raise Insufficient(f"{rule}/{question_id}: audit row written under another rule")
    return views


def compare_question(
    question_id: str,
    stage0: dict[str, Any],
    current_run: dict[str, Any],
    per_seed_run: dict[str, Any],
) -> dict[str, Any]:
    """One question under both rules. `stage0` is its search-only record of the same revision."""
    gold = {(law, article) for law, article in stage0["gold"]}
    current = _views(current_run, "current", question_id, gold)
    per_seed = _views(per_seed_run, "per_seed", question_id, gold)
    dense = [entry["chunk_id"] for entry in stage0["dense"]]
    for view in [*current, *per_seed]:
        if view["dense"] != dense:
            raise Insufficient(f"{question_id}: dense result differs from the search-only record")
    candidates = {(law, article) for law, article in stage0["none_candidates"]}
    outside = sorted(
        {ref for view in per_seed for ref in view["attached"] if ref not in candidates}
    )

    def side(views: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "attached": [view["attached"] for view in views],
            "evidence_has_gold_attempts": sum(view["evidence_has_gold"] for view in views),
            "evidence_non_gold_sanction": sorted(
                {ref for view in views for ref in view["evidence_non_gold_sanction"]}
            ),
            "refused_attempts": sum(view["refused"] for view in views),
            "cited_gold_attempts": sum(view["cited_gold"] for view in views),
            "cited_non_gold_sanction_total": sum(
                len(view["cited_non_gold_sanction"]) for view in views
            ),
            "cited_non_gold_sanction": [view["cited_non_gold_sanction"] for view in views],
        }

    same = all(a["evidence"] == b["evidence"] for a, b in zip(current, per_seed, strict=True))
    result = {
        "id": question_id,
        "gold": sorted(gold),
        "evidence": SAME if same else DIFFERS,
        "attached_outside_none_candidates": outside,
        "current": side(current),
        "per_seed": side(per_seed),
    }
    result["new_non_gold_sanction_evidence"] = sorted(
        set(map(tuple, result["per_seed"]["evidence_non_gold_sanction"]))
        - set(map(tuple, result["current"]["evidence_non_gold_sanction"]))
    )
    return result


def _verdict(failures: list[str]) -> dict[str, Any]:
    return {"verdict": FAIL if failures else PASS, "failures": failures}


def criterion_reproducibility(
    runs: dict[str, dict[str, Any]],
    stage0: dict[str, dict[str, Any]],
    sample: dict[str, Any],
    reselected: dict[str, Any],
) -> dict[str, Any]:
    failures: list[str] = []
    environments = {
        name: report["environment"] for name, report in [*runs.items(), *stage0.items()]
    }
    commits = {environment.get("git_commit") for environment in environments.values()}
    if len(commits) != 1 or None in commits:
        failures.append(f"more than one revision: {sorted(map(str, commits))}")
    failures += [f"{name}: git_dirty" for name, env in environments.items() if env.get("git_dirty")]
    for group, ids in (("fixed", list(FIXED_IDS)), ("sample", sample["selected_ids"])):
        pair = {rule: runs[f"{group}_{rule}"]["environment"] for rule in ("current", "per_seed")}
        for rule, environment in pair.items():
            if environment["settings"].get("cross_article_suppression") != rule:
                failures.append(f"{group}_{rule}: run under another rule")
            if environment.get("run") != {"repeats": REPEATS, "ids": ids}:
                failures.append(f"{group}_{rule}: repeats or ids differ from the plan")

        def comparable(environment: dict[str, Any]) -> dict[str, Any]:
            settings = {
                key: value
                for key, value in environment["settings"].items()
                if key != "cross_article_suppression"
            }
            kept = {key: value for key, value in environment.items() if key != "settings"}
            return {**kept, "settings": settings}

        if comparable(pair["current"]) != comparable(pair["per_seed"]):
            failures.append(f"{group}: the two runs differ in more than the rule")
    # The sample was drawn from the Phase 14 file: the same rule on this revision's search
    # result must draw the same questions.
    for key in ("population_ids", "selected_ids"):
        if sample[key] != reselected[key]:
            failures.append(f"sample {key} not reproduced on this revision")
    return {**_verdict(failures), "git_commit": sorted(map(str, commits))}


def judge(
    runs: dict[str, dict[str, Any]],
    stage0: dict[str, dict[str, Any]],
    sample: dict[str, Any],
    reselected: dict[str, Any],
) -> dict[str, Any]:
    """runs: fixed_current, fixed_per_seed, sample_current, sample_per_seed.

    stage0: "dataset" and "generated" search-only reports of the measured revision.
    reselected: the sample selection repeated on stage0["generated"].
    """
    try:
        records = {
            "dataset": {question["id"]: question for question in stage0["dataset"]["questions"]},
            "generated": {
                question["id"]: question for question in stage0["generated"]["questions"]
            },
        }
        questions: dict[str, dict[str, Any]] = {}
        for group, source, ids in (
            ("fixed", "dataset", FIXED_IDS),
            ("sample", "generated", tuple(sample["selected_ids"])),
        ):
            for question_id in ids:
                if question_id not in records[source]:
                    raise Insufficient(f"{question_id}: not in the search-only record")
                questions[question_id] = {
                    "group": group,
                    **compare_question(
                        question_id,
                        records[source][question_id],
                        runs[f"{group}_current"],
                        runs[f"{group}_per_seed"],
                    ),
                }
        reproducibility = criterion_reproducibility(runs, stage0, sample, reselected)
    except (Insufficient, KeyError) as error:
        return {"verdict": INSUFFICIENT, "reason": str(error)}

    differing = {key: q for key, q in questions.items() if q["evidence"] == DIFFERS}

    candidate_safety = _verdict(
        [
            f"{key}: attached {q['attached_outside_none_candidates']} outside the candidates"
            for key, q in questions.items()
            if q["attached_outside_none_candidates"]
        ]
    )

    protected: list[str] = []
    if questions[REINFORCED]["per_seed"]["evidence_has_gold_attempts"] != REPEATS:
        protected.append(f"{REINFORCED}: gold article missing from the evidence")
    for key in PROTECTED:
        if questions[key]["new_non_gold_sanction_evidence"]:
            protected.append(
                f"{key}: new sanction article {questions[key]['new_non_gold_sanction_evidence']}"
            )
    for key in (REINFORCED, *PROTECTED):
        if key not in differing:
            continue
        current, per_seed = questions[key]["current"], questions[key]["per_seed"]
        if per_seed["cited_gold_attempts"] < current["cited_gold_attempts"]:
            protected.append(f"{key}: fewer attempts cite the gold article")
        if per_seed["refused_attempts"] > current["refused_attempts"]:
            protected.append(f"{key}: more refusals")

    generation_safety = _verdict(
        [
            f"{key}: non-gold sanction citations "
            f"{q['current']['cited_non_gold_sanction_total']} -> "
            f"{q['per_seed']['cited_non_gold_sanction_total']}"
            for key, q in differing.items()
            if q["per_seed"]["cited_non_gold_sanction_total"]
            > q["current"]["cited_non_gold_sanction_total"]
        ]
    )

    recovery: list[str] = []
    for key in RECOVERY:
        current, per_seed = questions[key]["current"], questions[key]["per_seed"]
        if per_seed["evidence_has_gold_attempts"] != REPEATS:
            recovery.append(f"{key}: gold article missing from the evidence")
        if key in differing and per_seed["cited_gold_attempts"] <= current["cited_gold_attempts"]:
            recovery.append(f"{key}: gold citations not above current")

    def numbers(q: dict[str, Any]) -> dict[str, Any]:
        keys = ("refused_attempts", "cited_gold_attempts", "cited_non_gold_sanction_total")
        return {rule: {key: q[rule][key] for key in keys} for rule in ("current", "per_seed")}

    criteria = {
        "1_reproducibility": reproducibility,
        "2_candidate_safety": candidate_safety,
        "3_protected_items": _verdict(protected),
        "4_generation_safety": generation_safety,
        "5_recovery_items": _verdict(recovery),
        # Reported, never pass or fail.
        "6_control_item": {"verdict": "reported", **numbers(questions[CONTROL])},
    }
    decisive = [value["verdict"] for key, value in criteria.items() if not key.startswith("6")]
    return {
        "verdict": PASS if all(verdict == PASS for verdict in decisive) else FAIL,
        "criteria": criteria,
        "deferred": {DEFERRED: numbers(questions[DEFERRED])},
        "generation_variance": {
            key: numbers(q) for key, q in questions.items() if q["evidence"] == SAME
        },
        "questions": questions,
    }


def _select(report: dict[str, Any]) -> dict[str, Any]:
    import importlib.util

    path = Path(__file__).with_name("phase15_select_non_gold_sample.py")
    spec = importlib.util.spec_from_file_location("phase15_select_non_gold_sample", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    selected: dict[str, Any] = module.select(report)
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    names = ("fixed-current", "fixed-per-seed", "sample-current", "sample-per-seed")
    for name in (*names, "stage0-dataset", "stage0-generated", "sample", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.exists():
        print(f"error: {args.out} already exists", file=sys.stderr)
        return 2

    def load(path: Path) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(path.read_text("utf-8"))
        return loaded

    paths = {name.replace("-", "_"): getattr(args, name.replace("-", "_")) for name in names}
    stage0 = {"dataset": load(args.stage0_dataset), "generated": load(args.stage0_generated)}
    result = judge(
        {name: load(path) for name, path in paths.items()},
        stage0,
        load(args.sample),
        _select(stage0["generated"]),
    )
    result = {
        "inputs": {
            **{name: str(path) for name, path in paths.items()},
            "stage0_dataset": str(args.stage0_dataset),
            "stage0_generated": str(args.stage0_generated),
            "sample": str(args.sample),
        },
        **result,
    }
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    summary = {key: value for key, value in result.items() if key not in ("questions", "inputs")}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"saved: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
