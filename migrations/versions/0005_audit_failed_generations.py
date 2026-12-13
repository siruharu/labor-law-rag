"""Keep the raw text of generations that failed citation verification.

Revision ID: 0005_audit_failed_generations
Revises: 0004_audit_generation_attempts
"""

from alembic import op

revision = "0005_audit_failed_generations"
down_revision = "0004_audit_generation_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable: rows written before this migration did not record failed generations.
    op.execute("ALTER TABLE answer_audit ADD COLUMN failed_generations jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE answer_audit DROP COLUMN failed_generations")
