"""Apply the answer_audit retention policy (NFR-AUDIT-01).

    uv run python -m labor_ai.audit.retention [--days N] [--mode delete|mask] [--dry-run]

Rows older than AUDIT_RETENTION_DAYS are deleted, or masked: the row and its diagnostic
fields stay, the question and answer text are blanked. Nothing runs this automatically;
schedule it (cron, systemd timer) where the service is operated.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, delete, func, select, update
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings
from labor_ai.db.models import AnswerAudit

MASK = "[masked]"


@dataclass(frozen=True)
class RetentionResult:
    mode: str
    cutoff: datetime
    affected: int
    dry_run: bool


def apply_retention(
    session: Session,
    days: int,
    mode: str,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> RetentionResult:
    """Delete or mask answer_audit rows created more than `days` days before `now`."""
    if days < 1:
        raise ValueError("days must be at least 1")
    if mode not in {"delete", "mask"}:
        raise ValueError("mode must be delete or mask")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    expired = AnswerAudit.created_at < cutoff
    if mode == "mask":
        # Rows masked by an earlier run are left alone, so the count is what changes now.
        expired = expired & (AnswerAudit.question != MASK)
    if dry_run:
        count = session.scalar(select(func.count(AnswerAudit.id)).where(expired)) or 0
        return RetentionResult(mode, cutoff, int(count), True)
    if mode == "delete":
        result = session.execute(delete(AnswerAudit).where(expired))
    else:
        result = session.execute(
            update(AnswerAudit)
            .where(expired)
            .values(question=MASK, answer=MASK, failed_generations=None)
        )
    session.commit()
    return RetentionResult(mode, cutoff, int(result.rowcount or 0), False)  # type: ignore[attr-defined]


def main(argv: list[str] | None = None) -> int:
    settings = Settings()
    parser = argparse.ArgumentParser(description="Apply the answer_audit retention policy.")
    parser.add_argument("--days", type=int, default=settings.audit_retention_days)
    parser.add_argument("--mode", choices=["delete", "mask"], default=settings.audit_retention_mode)
    parser.add_argument("--dry-run", action="store_true", help="count rows, change nothing")
    args = parser.parse_args(argv)
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            result = apply_retention(session, args.days, args.mode, dry_run=args.dry_run)
    finally:
        engine.dispose()
    verb = "would affect" if result.dry_run else "affected"
    print(f"mode={result.mode} cutoff={result.cutoff.isoformat()} {verb} {result.affected} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
