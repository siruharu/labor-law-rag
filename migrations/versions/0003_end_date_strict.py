"""Reject empty document version ranges.

Revision ID: 0003_end_date_strict
Revises: 0002_nulls_not_distinct
"""

from alembic import op

revision = "0003_end_date_strict"
down_revision = "0002_nulls_not_distinct"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE document_version DROP CONSTRAINT ck_version_end_after_effective")
    op.execute(
        """
        ALTER TABLE document_version
        ADD CONSTRAINT ck_version_end_after_effective
        CHECK (end_date IS NULL OR end_date > effective_date)
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE document_version DROP CONSTRAINT ck_version_end_after_effective")
    op.execute(
        """
        ALTER TABLE document_version
        ADD CONSTRAINT ck_version_end_after_effective
        CHECK (end_date IS NULL OR end_date >= effective_date)
        """
    )
