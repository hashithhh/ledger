"""Baseline: empty. Establishes the migration chain; no tables.

Revision ID: 0001
Revises:
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
"""

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
