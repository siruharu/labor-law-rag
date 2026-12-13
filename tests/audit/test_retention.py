from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from labor_ai.audit.retention import MASK, apply_retention
from labor_ai.db.models import AnswerAudit

NOW = datetime(2026, 12, 13, tzinfo=UTC)
PREFIX = "retention-test-"


def add_audit(session, name: str, age_days: int) -> None:
    session.add(
        AnswerAudit(
            request_id=PREFIX + name,
            question="내 급여 명세서에 대한 질문",
            as_of=date(2026, 12, 12),
            provider="ollama",
            llm_model_version="qwen-test",
            embedder_model_version="embedder-v1",
            prompt_hash="0" * 64,
            citation_verifier_version="v2",
            retrieval_params={"k": 10, "state": "ok"},
            retrieved_refs=[{"chunk_id": 1}],
            citations_resolved=[],
            answer="답변 본문",
            grounding_ok=True,
            generation_attempts=1,
            failed_generations=[{"attempt": 1, "raw_answer": "실패 원문"}],
            external_llm_used=False,
            created_at=NOW - timedelta(days=age_days),
        )
    )
    session.flush()


def rows(session) -> dict[str, AnswerAudit]:
    session.expire_all()
    found = session.scalars(
        select(AnswerAudit).where(AnswerAudit.request_id.like(PREFIX + "%"))
    ).all()
    return {row.request_id.removeprefix(PREFIX): row for row in found}


@pytest.mark.db
def test_delete_removes_only_expired_rows(db_session) -> None:
    add_audit(db_session, "old", 91)
    add_audit(db_session, "edge", 90)
    add_audit(db_session, "new", 1)
    # Use a cutoff no real row in the development database can be older than.
    result = apply_retention(db_session, 90, "delete", now=NOW - timedelta(days=0))

    remaining = rows(db_session)
    assert "old" not in remaining
    assert {"edge", "new"} <= set(remaining)
    assert result.mode == "delete" and result.affected >= 1 and result.dry_run is False


@pytest.mark.db
def test_mask_keeps_the_row_and_blanks_text(db_session) -> None:
    add_audit(db_session, "old", 400)
    add_audit(db_session, "new", 1)

    first = apply_retention(db_session, 365, "mask", now=NOW)
    second = apply_retention(db_session, 365, "mask", now=NOW)

    found = rows(db_session)
    old = found["old"]
    assert (old.question, old.answer, old.failed_generations) == (MASK, MASK, None)
    # Diagnostic fields survive masking.
    assert old.retrieval_params["state"] == "ok" and old.generation_attempts == 1
    assert found["new"].question == "내 급여 명세서에 대한 질문"
    assert first.affected >= 1
    assert second.affected == 0  # already masked rows are not counted again


@pytest.mark.db
def test_dry_run_counts_without_changing(db_session) -> None:
    add_audit(db_session, "old", 400)

    result = apply_retention(db_session, 365, "delete", now=NOW, dry_run=True)

    assert result.dry_run is True and result.affected >= 1
    assert "old" in rows(db_session)


@pytest.mark.parametrize(("days", "mode"), [(0, "delete"), (30, "archive")])
def test_invalid_arguments_are_rejected(days: int, mode: str) -> None:
    with pytest.raises(ValueError):
        apply_retention(None, days, mode)  # type: ignore[arg-type]
