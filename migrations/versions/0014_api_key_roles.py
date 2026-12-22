"""API keys carry a role, so the key in CI cannot approve its own cases (ADR-024).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22

SQL-first. Existing keys become `full`, which is what every key could do before.
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE api_keys ADD COLUMN role text NOT NULL DEFAULT 'full' "
        "CHECK (role IN ('full', 'agent', 'ci', 'reviewer'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE api_keys DROP COLUMN role")
