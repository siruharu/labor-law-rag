"""Make provision location uniqueness NULL-safe.

Revision ID: 0002_nulls_not_distinct
Revises: 0001_initial
"""

from alembic import op

revision = "0002_nulls_not_distinct"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE provision DROP CONSTRAINT uq_provision_location")
    op.execute(
        """
        ALTER TABLE provision
        ADD CONSTRAINT uq_provision_location
        UNIQUE NULLS NOT DISTINCT (version_id, article_no, paragraph_no)
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE provision DROP CONSTRAINT uq_provision_location")
    op.execute(
        """
        ALTER TABLE provision
        ADD CONSTRAINT uq_provision_location
        UNIQUE (version_id, article_no, paragraph_no)
        """
    )
