import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import pytest

RUN_PATH = Path(__file__).resolve().parents[2] / "eval" / "run.py"
spec = importlib.util.spec_from_file_location("eval_run", RUN_PATH)
assert spec is not None and spec.loader is not None
run = importlib.util.module_from_spec(spec)
sys.modules["eval_run"] = run
spec.loader.exec_module(run)

GOOD = {
    "id": "q1",
    "q": "해고 예고는 며칠 전에 해야 하나요?",
    "as_of": "2026-12-12",
    "gold_citations": [{"law_name": "근로기준법", "article_no": "26"}],
    "expected_phrases": ["30일"],
    "must_refuse": False,
}
REFUSE = {
    "id": "q2",
    "q": "최저임금은 얼마인가요?",
    "as_of": "2026-12-12",
    "gold_citations": [],
    "expected_phrases": [],
    "must_refuse": True,
}


def write(tmp_path: Path, rows: list[object]) -> Path:
    path = tmp_path / "dataset.jsonl"
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows), "utf-8")
    return path


def retrieved(*articles: str, similarity: float = 0.7) -> list[dict[str, object]]:
    return [
        {
            "law_name": "근로기준법",
            "article_no": article,
            "paragraph_no": None,
            "version_id": 1,
            "similarity": similarity - index * 0.05,
        }
        for index, article in enumerate(articles)
    ]


def ok_body(answer: str, cited: list[str], ranked: list[str]) -> dict[str, object]:
    return {
        "state": "ok",
        "answer": answer,
        "citations": [{"law_name": "근로기준법", "article_no": article} for article in cited],
        "retrieved": retrieved(*ranked),
        "request_id": "r",
    }


def test_load_dataset_accepts_valid_rows(tmp_path: Path) -> None:
    items = run.load_dataset(write(tmp_path, [GOOD, REFUSE]))

    assert [item.id for item in items] == ["q1", "q2"]
    assert items[0].gold == (("근로기준법", "26"),)
    assert items[0].as_of == date(2026, 12, 12)


def test_empty_or_missing_dataset_fails(tmp_path: Path) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n\n", "utf-8")

    with pytest.raises(run.DatasetError, match="empty"):
        run.load_dataset(empty)
    with pytest.raises(run.DatasetError, match="not found"):
        run.load_dataset(tmp_path / "nope.jsonl")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"expected_phrases": None, "_drop": "must_refuse"}, "missing field"),
        ({"as_of": "2026/12/12"}, "ISO date"),
        ({"must_refuse": "no"}, "true or false"),
        ({"gold_citations": [{"law_name": "근로기준법"}]}, "article_no"),
        ({"gold_citations": [{"law_name": "근로기준법", "article_no": "제26조"}]}, "article_no"),
        ({"gold_citations": ["근로기준법 제26조"]}, "gold citation must be"),
        ({"gold_citations": []}, "at least one gold"),
        ({"expected_phrases": [""]}, "expected_phrases"),
        ({"q": " "}, "q must be"),
        ({"must_refuse": True}, "cannot have gold"),
    ],
)
def test_invalid_rows_fail_with_line_number(
    tmp_path: Path,
    change: dict[str, object],
    message: str,
) -> None:
    row = {**GOOD, **change}
    if "_drop" in row:
        row.pop(str(row.pop("_drop")))

    with pytest.raises(run.DatasetError, match=message) as raised:
        run.load_dataset(write(tmp_path, [REFUSE, row]))
    assert "line 2" in str(raised.value)


def test_duplicate_ids_and_bad_json_fail(tmp_path: Path) -> None:
    with pytest.raises(run.DatasetError, match="duplicate id"):
        run.load_dataset(write(tmp_path, [GOOD, GOOD]))
    broken = tmp_path / "broken.jsonl"
    broken.write_text('{"id": "q1"', "utf-8")
    with pytest.raises(run.DatasetError, match="invalid JSON"):
        run.load_dataset(broken)


def test_gold_citation_must_exist_in_corpus(tmp_path: Path) -> None:
    items = run.load_dataset(write(tmp_path, [GOOD, REFUSE]))

    run.validate_against_corpus(items, lambda as_of: {("근로기준법", "26")})
    with pytest.raises(run.DatasetError, match="제26조 is not in the corpus"):
        run.validate_against_corpus(items, lambda as_of: {("근로기준법", "27")})
    with pytest.raises(run.DatasetError, match="no searchable law version"):
        run.validate_against_corpus(items, lambda as_of: set())


def test_score_answerable_item() -> None:
    item = run.parse_item(GOOD, 1)
    body = ok_body("적어도 30 일 전에 예고해야 한다 [[1]]", ["26", "24"], ["24", "26", "27"])

    result = run.score_item(item, 200, body, 1.5)

    assert result.outcome == run.ANSWERED and result.refusal_correct is True
    assert result.gold_rank == 2
    assert result.gold_recall_at_k == 1.0
    assert result.top1_similarity == pytest.approx(0.7)
    assert result.gold_best_similarity == pytest.approx(0.65)
    assert result.citation_precision == 0.5
    assert result.citation_recall == 1.0
    assert result.expected_phrase_hits == [True]


def test_score_answerable_item_that_was_refused() -> None:
    item = run.parse_item(GOOD, 1)
    body = {"state": "no_match", "answer": "30일", "citations": [], "retrieved": retrieved("27")}

    result = run.score_item(item, 200, body, 0.2)

    assert result.outcome == run.REFUSED and result.refusal_correct is False
    assert result.gold_rank is None and result.gold_recall_at_k == 0.0
    assert result.citation_precision is None and result.citation_recall == 0.0
    assert result.expected_phrase_hits == [False]


@pytest.mark.parametrize(
    ("status", "body", "outcome", "correct"),
    [
        (200, {"state": "no_match", "retrieved": retrieved("2")}, "refused", True),
        (200, {"state": "out_of_coverage", "retrieved": []}, "refused", True),
        (422, {"detail": "as_of is too far in the future"}, "rejected", True),
        (200, ok_body("답변 [[1]]", ["2"], ["2"]), "answered", False),
        (503, {"detail": {"state": "llm_unavailable"}}, "error", False),
        (200, {"state": "surprise"}, "error", False),
    ],
)
def test_score_must_refuse_item(
    status: int,
    body: dict[str, object],
    outcome: str,
    correct: bool,
) -> None:
    result = run.score_item(run.parse_item(REFUSE, 1), status, body, 0.1)

    assert result.outcome == outcome
    assert result.refusal_correct is correct
    assert result.citation_precision is None and result.gold_rank is None


def test_aggregate_and_threshold_table() -> None:
    answerable = run.parse_item(GOOD, 1)
    refuse = run.parse_item(REFUSE, 2)
    results = [
        run.score_item(answerable, 200, ok_body("30일 [[1]]", ["26"], ["26", "24"]), 1.0),
        run.score_item(answerable, 200, ok_body("모름 [[1]]", ["24"], ["24", "27"]), 2.0),
        run.score_item(
            refuse, 200, {"state": "no_match", "retrieved": retrieved("2", similarity=0.5)}, 0.5
        ),
        run.score_item(refuse, 200, ok_body("답 [[1]]", ["2"], ["2"]), 0.5),
    ]

    metrics = run.aggregate(results, k=5)

    assert metrics["outcomes"] == {"answered": 3, "refused": 1, "rejected": 0, "error": 0}
    assert metrics["retrieval"]["hit@1"] == 0.5
    assert metrics["retrieval"]["hit@5"] == 0.5
    assert "hit@10" not in metrics["retrieval"]
    assert metrics["retrieval"]["mean_reciprocal_rank"] == 0.5
    assert metrics["citation"] == {
        "precision": 0.5,
        "precision_n": 2,
        "recall": 0.5,
        "recall_n": 2,
    }
    assert metrics["expected_phrase"]["all_phrases_hit"] == 0.5
    assert metrics["refusal"]["accuracy"] == 0.75
    assert metrics["refusal"]["wrongly_answered_ids"] == ["q2"]
    assert metrics["refusal"]["wrongly_refused_ids"] == []

    table = {row["threshold"]: row for row in run.threshold_table(results)}
    assert table[0.3]["answerable_with_top1_kept"] == 1.0
    assert table[0.3]["must_refuse_fully_blocked"] == 0.0
    assert table[0.6]["must_refuse_fully_blocked"] == 0.5
    assert table[0.75]["answerable_with_gold_kept"] == 0.0
    assert table[0.75]["must_refuse_fully_blocked"] == 1.0


def test_main_rejects_invalid_dataset_before_running(tmp_path: Path, capsys) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", "utf-8")

    assert run.main(["--dataset", str(empty), "--out-dir", str(tmp_path / "runs")]) == 2
    assert "dataset is empty" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_generation_attempts_come_from_audit_by_request_id() -> None:
    item = run.parse_item(GOOD, 1)
    body = ok_body("적어도 30 일 전에 예고해야 한다 [[1]]", ["26"], ["26"])
    answered = run.score_item(item, 200, {**body, "request_id": "r-1"}, 1.0)
    unknown = run.score_item(item, 200, {**body, "request_id": "r-missing"}, 1.0)
    rejected = run.score_item(item, 422, {"detail": "bad"}, 0.1)
    asked: list[list[str]] = []

    def lookup(request_ids: list[str]) -> dict[str, int | None]:
        asked.append(request_ids)
        return {"r-1": 2}

    run.attach_generation_attempts([answered, unknown, rejected], lookup)

    assert asked == [["r-1", "r-missing"]]
    assert answered.generation_attempts == 2
    # No audit row, or no request_id at all: left unrecorded, never guessed.
    assert unknown.generation_attempts is None
    assert rejected.generation_attempts is None
    metrics = run.aggregate([answered, unknown, rejected], 10)
    assert metrics["generation"] == {"recorded_n": 1, "regenerated_ids": [answered.id]}


def test_repeat_summary_keeps_distribution_separate_from_single_run() -> None:
    item = run.parse_item(GOOD, 1)
    good = ok_body("적어도 30 일 전에 예고해야 한다 [[1]]", ["26"], ["26"])
    refused = {"state": "grounding_failed", "answer": "거절", "citations": [], "retrieved": []}
    attempts = [
        [
            run.score_item(item, 200, {**good, "request_id": "a1"}, 1.0),
            run.score_item(item, 200, {**refused, "request_id": "a2"}, 2.0),
            run.score_item(item, 200, {**good, "request_id": "a3"}, 1.0),
        ]
    ]
    run.attach_generation_attempts(attempts[0], lambda ids: {"a1": 1, "a2": 2, "a3": 1})

    first = [item_attempts[0] for item_attempts in attempts]
    report = run.build_report([item], first, {}, 10, run.datetime.now(run.UTC), attempts)

    # Single-run fields describe the first attempt only.
    assert report["metrics"]["outcomes"][run.ANSWERED] == 1
    assert report["items"][0]["request_id"] == "a1"
    summary = report["repeats"]["items"][item.id]
    assert report["repeats"]["n"] == 3
    assert summary["outcomes"] == {run.ANSWERED: 2, run.REFUSED: 1}
    assert summary["states"] == {"grounding_failed": 1, "ok": 2}
    assert summary["refusal_accuracy"] == 0.6667
    assert summary["expected_phrase_all"] == {"False": 1, "True": 2}
    assert summary["regenerated_n"] == 1
    assert [(a["attempt"], a["request_id"]) for a in summary["attempts"]] == [
        (1, "a1"),
        (2, "a2"),
        (3, "a3"),
    ]


def test_audit_details_are_kept_per_attempt() -> None:
    item = run.parse_item(GOOD, 1)
    body = ok_body("적어도 30 일 전에 예고해야 한다 [[1]]", ["26"], ["26"])
    attempts = [
        [
            run.score_item(item, 200, {**body, "request_id": "a1"}, 1.0),
            run.score_item(item, 200, {**body, "request_id": "a2"}, 1.0),
            run.score_item(item, 422, {"detail": "bad"}, 0.1),
        ]
    ]
    ref = {"law_name": "근로기준법", "article_no": "26", "paragraph_no": None, "version_id": 1}
    added = {
        **ref,
        "article_no": "110",
        "chunk_id": 9,
        "retrieval_origin": "cross_article",
        "cross_article_from": {"law_name": "근로기준법", "article_no": "26"},
        "source_url": "https://example.test",
    }
    recorded = run.audit_details(
        {"cross_article_suppression": "narrow", "cross_article_suppressed": False, "k": 10},
        [{**ref, "chunk_id": 3, "similarity": 0.7, "retrieval_origin": "dense"}, added],
        [{**ref, "chunk_id": 3, "label": 1, "시행일": "2019-01-15"}],
    )
    asked: list[list[str]] = []

    def lookup(request_ids: list[str]) -> dict[str, dict[str, object]]:
        asked.append(request_ids)
        return {"a1": recorded}

    run.attach_audit_details(attempts[0], lookup)

    assert asked == [["a1", "a2"]]
    first, missing, rejected = attempts[0]
    assert first.audit is not None
    assert first.audit["cross_article_suppression"] == "narrow"
    assert first.audit["cross_article_suppressed"] is False
    assert [(r["article_no"], r["origin"]) for r in first.audit["retrieved_refs"]] == [
        ("26", "dense"),
        ("110", "cross_article"),
    ]
    assert first.audit["retrieved_refs"][1]["cross_article_from"]["article_no"] == "26"
    assert "source_url" not in first.audit["retrieved_refs"][1]
    assert first.audit["citations_resolved"] == [{"label": 1, **ref, "chunk_id": 3}]
    # No audit row, or no request_id: recorded as absent, not as an empty result.
    assert missing.audit is None and rejected.audit is None

    report = run.build_report([item], [first], {}, 10, run.datetime.now(run.UTC), attempts)
    saved = report["repeats"]["items"][item.id]["attempts"]
    assert saved[0]["audit"] == recorded and saved[1]["audit"] is None
    assert [r["article_no"] for r in saved[0]["retrieved"]] == ["26"]
    assert report["items"][0]["audit"] == recorded


def test_audit_details_carry_article_titles_when_given() -> None:
    ref = {"law_name": "근로기준법", "article_no": "110", "version_id": 1, "chunk_id": 9}

    details = run.audit_details(
        {},
        [ref, {**ref, "article_no": "26", "chunk_id": 3}],
        [{**ref, "label": 1}],
        {(1, "110"): "벌칙"},
    )

    assert [entry["title"] for entry in details["retrieved_refs"]] == ["벌칙", None]
    assert details["citations_resolved"][0]["title"] == "벌칙"


def test_main_keeps_an_existing_output_file(tmp_path: Path, capsys) -> None:
    existing = tmp_path / "run.json"
    existing.write_text("{}", "utf-8")

    assert run.main(["--dataset", str(tmp_path / "none.jsonl"), "--out", str(existing)]) == 2
    assert "already exists" in capsys.readouterr().err
    assert existing.read_text("utf-8") == "{}"


def test_audit_details_of_a_row_written_before_the_setting_have_no_rule_name() -> None:
    details = run.audit_details({"cross_article_suppressed": True}, [], [])

    assert details["cross_article_suppression"] is None
    assert details["cross_article_suppressed"] is True
    assert details["retrieved_refs"] == [] and details["citations_resolved"] == []


def test_single_run_report_has_no_repeats_field() -> None:
    item = run.parse_item(GOOD, 1)
    result = run.score_item(item, 200, ok_body("30일 [[1]]", ["26"], ["26"]), 1.0)

    report = run.build_report([item], [result], {}, 10, run.datetime.now(run.UTC), [[result]])

    assert "repeats" not in report


def test_select_items_filters_and_rejects_unknown_ids(tmp_path: Path) -> None:
    items = run.load_dataset(write(tmp_path, [GOOD, REFUSE]))

    assert [item.id for item in run.select_items(items, [items[1].id])] == [items[1].id]
    with pytest.raises(run.DatasetError, match="unknown item ids"):
        run.select_items(items, ["nope"])


def _added(article: str) -> dict[str, object]:
    """A chunk appended by article reference: no similarity, marked cross_article."""
    return {
        "law_name": "근로기준법",
        "article_no": article,
        "paragraph_no": None,
        "version_id": 1,
        "distance": None,
        "similarity": None,
        "retrieval_origin": "cross_article",
    }


def test_chunk_added_by_reference_is_kept_out_of_rank_and_similarity_metrics() -> None:
    item = run.parse_item(GOOD, 1)
    body = ok_body("적어도 30일 전에 예고해야 한다 [[3]]", ["26"], ["24", "27"])
    # The gold article is not among the dense results; it was appended by reference.
    body["retrieved"] = [*retrieved("24", "27"), _added("26"), _added("110")]

    result = run.score_item(item, 200, body, 1.0)

    assert result.gold_rank is None
    assert result.gold_recall_at_k == 0.0
    assert result.gold_best_similarity is None
    assert result.top1_similarity == pytest.approx(0.7)
    assert (result.cross_article_count, result.cross_article_gold) == (2, True)
    # Citations are scored on what was cited, wherever the chunk came from.
    assert result.citation_precision == 1.0 and result.citation_recall == 1.0
    assert [entry["origin"] for entry in result.retrieved] == [
        "dense",
        "dense",
        "cross_article",
        "cross_article",
    ]

    metrics = run.aggregate([result], k=10)
    assert metrics["retrieval"]["hit@10"] == 0.0
    assert metrics["cross_article"] == {"added_ids": ["q1"], "gold_added_ids": ["q1"]}
    run.threshold_table([result])
    run.similarity_summary([result])


def test_dense_only_payload_reports_no_added_chunk() -> None:
    item = run.parse_item(GOOD, 1)
    body = ok_body("적어도 30일 전에 예고해야 한다 [[1]]", ["26"], ["26", "27"])

    result = run.score_item(item, 200, body, 1.0)

    assert result.gold_rank == 1
    assert (result.cross_article_count, result.cross_article_gold) == (0, False)
    assert run.aggregate([result], k=10)["cross_article"] == {
        "added_ids": [],
        "gold_added_ids": [],
    }


def test_refusal_item_with_only_added_context_has_no_similarity() -> None:
    item = run.parse_item(REFUSE, 1)
    body = {"state": "no_match", "answer": "", "citations": [], "retrieved": [_added("110")]}

    result = run.score_item(item, 200, body, 1.0)

    assert result.top1_similarity is None and result.cross_article_count == 1
