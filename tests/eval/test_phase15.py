import copy
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

EVAL = Path(__file__).resolve().parents[2] / "eval"


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"eval_{name}", EVAL / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"eval_{name}"] = module
    spec.loader.exec_module(module)
    return module


select = _load("phase15_select_non_gold_sample")
judge = _load("phase15_judge")

LAW = "갑법"
TITLES = {"8": "폭행의 금지", "9": "신고", "107": "벌칙", "109": "벌칙", "116": "과태료"}


def _stage0_question(
    question_id: str, per_seed: list[str], current: list[str], gold: str = "107"
) -> dict[str, Any]:
    def variant(added: list[str]) -> dict[str, Any]:
        return {
            "suppressed": False,
            "added": [[LAW, article] for article in added],
            "added_non_gold": [[LAW, article] for article in added if article != gold],
        }

    return {
        "id": question_id,
        "question": f"{question_id} 규정을 위반하면 어떤 처벌을 받나요?",
        "as_of": "2026-12-12",
        "gold": [[LAW, gold]],
        "dense": [{"chunk_id": 1}, {"chunk_id": 2}],
        "none_candidates": [[LAW, "107"], [LAW, "109"]],
        "variants": {"per_seed": variant(per_seed), "current": variant(current)},
    }


def test_population_is_questions_that_gain_a_non_gold_article_only_under_per_seed() -> None:
    questions = [
        _stage0_question("c", ["107", "109"], []),
        _stage0_question("a", ["109"], ["107"]),
        _stage0_question("both", ["109"], ["109"]),
        _stage0_question("gold-only", ["107"], []),
    ]

    assert [question["id"] for question in select.population(questions)] == ["a", "c"]


def test_sample_positions_are_evenly_spaced_and_never_repeat() -> None:
    assert select.spaced_positions(20, 8) == [0, 2, 5, 7, 10, 12, 15, 17]
    assert select.spaced_positions(9, 8) == [0, 1, 2, 3, 4, 5, 6, 7]
    assert select.spaced_positions(3, 8) == [0, 1, 2]


def test_selection_is_reproducible_and_written_as_a_dataset(tmp_path: Path, capsys) -> None:
    questions = [_stage0_question(f"q{n:02d}", ["109"], []) for n in range(20)]
    source = tmp_path / "stage0.json"
    source.write_text(json.dumps({"questions": list(reversed(questions))}), "utf-8")
    out, dataset = tmp_path / "sample.json", tmp_path / "sample.jsonl"
    arguments = ["--stage0", str(source), "--out", str(out), "--dataset-out", str(dataset)]

    assert select.main(arguments) == 0

    saved = json.loads(out.read_text("utf-8"))
    assert saved["population_n"] == 20 and len(saved["input"]["sha256"]) == 64
    assert saved["selected_ids"] == [f"q{n:02d}" for n in (0, 2, 5, 7, 10, 12, 15, 17)]
    rows = [json.loads(line) for line in dataset.read_text("utf-8").splitlines()]
    assert [row["id"] for row in rows] == saved["selected_ids"]
    assert rows[0]["gold_citations"] == [{"law_name": LAW, "article_no": "107"}]
    assert rows[0]["must_refuse"] is False and rows[0]["expected_phrases"] == []
    # An existing output is never replaced.
    capsys.readouterr()
    assert select.main(arguments) == 2
    assert "already exists" in capsys.readouterr().err


def _ref(article: str, chunk_id: int, origin: str = "dense") -> dict[str, Any]:
    return {
        "law_name": LAW,
        "article_no": article,
        "version_id": 1,
        "chunk_id": chunk_id,
        "origin": origin,
        "title": TITLES[article],
    }


def _attempt(
    rule: str, attached: list[str], cited: list[str], outcome: str = "answered"
) -> dict[str, Any]:
    refs = [_ref("8", 1), _ref("9", 2)]
    refs += [_ref(article, 100 + int(article), "cross_article") for article in attached]
    return {
        "outcome": outcome,
        "audit": {
            "cross_article_suppression": rule,
            "retrieved_refs": refs,
            "citations_resolved": [_ref(article, 100 + int(article)) for article in cited],
        },
    }


def _run(rule: str, ids: list[str], attached: list[str], cited: list[str]) -> dict[str, Any]:
    return {
        "environment": {
            "git_commit": "abc",
            "git_dirty": False,
            "settings": {"cross_article_suppression": rule, "llm_temperature": 0.7},
            "run": {"repeats": 5, "ids": ids},
        },
        "repeats": {
            "items": {
                key: {"attempts": [_attempt(rule, attached, cited) for _ in range(5)]}
                for key in ids
            }
        },
    }


def _inputs() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A measurement that passes: per_seed attaches and cites the gold article everywhere."""
    fixed, sampled = list(judge.FIXED_IDS), ["s1", "s2"]
    runs = {
        "fixed_current": _run("current", fixed, [], []),
        "fixed_per_seed": _run("per_seed", fixed, ["107"], ["107"]),
        "sample_current": _run("current", sampled, [], []),
        "sample_per_seed": _run("per_seed", sampled, ["107"], ["107"]),
    }
    environment = {"git_commit": "abc", "git_dirty": False}
    stage0 = {
        "dataset": {
            "environment": environment,
            "questions": [_stage0_question(key, ["107"], []) for key in fixed],
        },
        "generated": {
            "environment": environment,
            "questions": [_stage0_question(key, ["107", "109"], []) for key in sampled],
        },
    }
    sample = {"population_ids": sampled, "selected_ids": sampled}
    return runs, stage0, sample, copy.deepcopy(sample)


def _set(run: dict[str, Any], key: str, attempts: list[dict[str, Any]]) -> None:
    run["repeats"]["items"][key]["attempts"] = attempts


def test_a_measurement_that_meets_every_criterion_passes() -> None:
    result = judge.judge(*_inputs())

    assert result["verdict"] == "pass"
    assert all(
        value["verdict"] == "pass"
        for key, value in result["criteria"].items()
        if not key.startswith("6")
    )
    assert result["criteria"]["6_control_item"]["verdict"] == "reported"
    assert result["questions"]["q056"]["evidence"] == "evidence_differs"
    assert result["deferred"]["q055"]["per_seed"]["cited_gold_attempts"] == 5


def test_dirty_or_mixed_revisions_fail_reproducibility() -> None:
    runs, stage0, sample, reselected = _inputs()
    runs["sample_per_seed"]["environment"]["git_dirty"] = True
    stage0["generated"]["environment"]["git_commit"] = "def"
    runs["fixed_per_seed"]["environment"]["settings"]["llm_temperature"] = 0.2
    reselected["selected_ids"] = ["s2"]

    result = judge.judge(runs, stage0, sample, reselected)

    assert result["verdict"] == "fail"
    failures = " / ".join(result["criteria"]["1_reproducibility"]["failures"])
    assert "more than one revision" in failures and "sample_per_seed: git_dirty" in failures
    assert "fixed: the two runs differ in more than the rule" in failures
    assert "sample selected_ids not reproduced" in failures


def test_an_article_outside_the_uncapped_candidates_fails_candidate_safety() -> None:
    runs, stage0, sample, reselected = _inputs()
    _set(runs["sample_per_seed"], "s1", [_attempt("per_seed", ["116"], []) for _ in range(5)])

    result = judge.judge(runs, stage0, sample, reselected)

    assert result["criteria"]["2_candidate_safety"]["verdict"] == "fail"
    assert result["verdict"] == "fail"


def test_protected_items_fail_on_a_new_sanction_article_a_lost_citation_or_a_refusal() -> None:
    runs, stage0, sample, reselected = _inputs()
    _set(runs["fixed_per_seed"], "q041", [_attempt("per_seed", [], []) for _ in range(5)])
    _set(runs["fixed_per_seed"], "q022", [_attempt("per_seed", ["109"], []) for _ in range(5)])
    _set(runs["fixed_current"], "q051", [_attempt("current", [], ["107"]) for _ in range(5)])
    refused = [_attempt("per_seed", ["107"], [], "refused")]
    cited = [_attempt("per_seed", ["107"], ["107"]) for _ in range(4)]
    _set(runs["fixed_per_seed"], "q051", refused + cited)

    failures = judge.judge(runs, stage0, sample, reselected)["criteria"]["3_protected_items"][
        "failures"
    ]

    assert "q041: gold article missing from the evidence" in failures
    assert any(failure.startswith("q022: new sanction article") for failure in failures)
    assert "q051: fewer attempts cite the gold article" in failures
    assert "q051: more refusals" in failures


def test_generation_safety_is_judged_per_question_not_on_the_total() -> None:
    runs, stage0, sample, reselected = _inputs()
    # s1 gets worse by one citation, s2 gets better by five: the total falls, s1 still fails.
    one = [_attempt("per_seed", ["107", "109"], ["109", "109"])]
    _set(
        runs["sample_per_seed"],
        "s1",
        one + runs["sample_per_seed"]["repeats"]["items"]["s1"]["attempts"][1:],
    )
    _set(runs["sample_current"], "s2", [_attempt("current", [], ["109"]) for _ in range(5)])

    result = judge.judge(runs, stage0, sample, reselected)

    assert result["criteria"]["4_generation_safety"]["failures"] == [
        "s1: non-gold sanction citations 0 -> 1"
    ]
    assert result["verdict"] == "fail"


def test_same_evidence_in_every_attempt_keeps_generation_differences_out_of_the_verdict() -> None:
    runs, stage0, sample, reselected = _inputs()
    # The control item gets the same evidence under both rules; only the answers differ.
    _set(runs["fixed_current"], "q046", [_attempt("current", [], []) for _ in range(5)])
    varied = [_attempt("per_seed", [], ["109"], "refused")]
    varied += [_attempt("per_seed", [], ["109"]) for _ in range(4)]
    _set(runs["fixed_per_seed"], "q046", varied)

    result = judge.judge(runs, stage0, sample, reselected)

    assert result["verdict"] == "pass"
    assert result["questions"]["q046"]["evidence"] == "evidence_same_all_attempts"
    assert result["generation_variance"]["q046"]["per_seed"] == {
        "refused_attempts": 1,
        "cited_gold_attempts": 0,
        "cited_non_gold_sanction_total": 5,
    }
    assert result["criteria"]["6_control_item"]["per_seed"]["refused_attempts"] == 1


def test_recovery_items_need_the_gold_article_in_evidence_and_more_citations() -> None:
    runs, stage0, sample, reselected = _inputs()
    _set(runs["fixed_per_seed"], "q056", [_attempt("per_seed", ["109"], []) for _ in range(5)])
    _set(runs["fixed_per_seed"], "q057", [_attempt("per_seed", ["107"], []) for _ in range(5)])
    # The deferred item cites nothing: reported, not a failure.
    _set(runs["fixed_per_seed"], "q055", [_attempt("per_seed", ["107"], []) for _ in range(5)])

    result = judge.judge(runs, stage0, sample, reselected)

    assert result["criteria"]["5_recovery_items"]["failures"] == [
        "q056: gold article missing from the evidence",
        "q056: gold citations not above current",
        "q057: gold citations not above current",
    ]
    assert result["deferred"]["q055"]["per_seed"]["cited_gold_attempts"] == 0


def test_missing_or_incomplete_raw_data_is_insufficient_not_estimated() -> None:
    cases = []
    for change in ("attempts", "audit", "title", "error", "dense", "missing"):
        runs, stage0, sample, reselected = _inputs()
        attempts = runs["fixed_per_seed"]["repeats"]["items"]["q058"]["attempts"]
        if change == "attempts":
            attempts.pop()
        elif change == "audit":
            attempts[0]["audit"] = None
        elif change == "title":
            del attempts[0]["audit"]["retrieved_refs"][0]["title"]
        elif change == "error":
            attempts[0]["outcome"] = "error"
        elif change == "dense":
            attempts[0]["audit"]["retrieved_refs"][0]["chunk_id"] = 7
        else:
            del runs["fixed_per_seed"]["repeats"]["items"]["q058"]
        cases.append(judge.judge(runs, stage0, sample, reselected))

    assert [case["verdict"] for case in cases] == ["insufficient"] * 6
    assert all(case["reason"] for case in cases)
