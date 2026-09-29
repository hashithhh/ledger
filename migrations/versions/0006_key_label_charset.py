"""API key labels: a restricted charset, because a label is the audit-log actor.

Revision ID: 0006
Revises: 0005
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
Labels are lowercase [a-z0-9_.-] and cannot contain ':', so reserved actors such as `admin:cli`
can never be taken by an API key.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE api_keys ADD CONSTRAINT api_keys_label_charset
        CHECK (label ~ '^[a-z0-9][a-z0-9_.-]{0,63}$');
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE api_keys DROP CONSTRAINT api_keys_label_charset;")
