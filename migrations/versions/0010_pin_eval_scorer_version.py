"""Pin each frozen regression case to the scorer version that proposed it.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE eval_run_cases ADD COLUMN scorer_version text;
    UPDATE eval_run_cases r SET scorer_version = c.scorer_version
    FROM cases c WHERE c.id = r.case_id;
    ALTER TABLE eval_run_cases ALTER COLUMN scorer_version SET NOT NULL;
    ALTER TABLE eval_run_cases ADD CONSTRAINT eval_scorer_version_nonblank
        CHECK (length(btrim(scorer_version)) > 0);
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE eval_run_cases DROP COLUMN scorer_version;")
