"""Index for dedup lookups: root cases by (project, scorer, signature).

Revision ID: 0007
Revises: 0006
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX cases_signature ON cases (project_id, scorer, signature, id) "
        "WHERE state <> 'duplicate';"
    )


def downgrade() -> None:
    op.execute("DROP INDEX cases_signature;")
