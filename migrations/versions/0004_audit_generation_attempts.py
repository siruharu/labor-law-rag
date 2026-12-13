"""Record how many LLM generations a query used.

Revision ID: 0004_audit_generation_attempts
Revises: 0003_end_date_strict
"""

from alembic import op

revision = "0004_audit_generation_attempts"
down_revision = "0003_end_date_strict"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable on purpose: rows written before this migration did not record the count,
    # and a default of 0 would claim that no generation ran.
    op.execute("ALTER TABLE answer_audit ADD COLUMN generation_attempts integer")
    op.execute(
        """
        ALTER TABLE answer_audit
        ADD CONSTRAINT ck_audit_generation_attempts
        CHECK (generation_attempts IS NULL OR generation_attempts >= 0)
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE answer_audit DROP CONSTRAINT ck_audit_generation_attempts")
    op.execute("ALTER TABLE answer_audit DROP COLUMN generation_attempts")
