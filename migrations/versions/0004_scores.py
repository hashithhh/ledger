"""Scores: one row per (turn, scorer, scorer_version); never a bare number.

Revision ID: 0004
Revises: 0003
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
The unique key makes score writes idempotent: a re-run of a job (lost lease, crash recovery)
cannot double-score (ADR-011, L7).
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE scores (
        id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        turn_id         text NOT NULL REFERENCES turns (turn_id) ON DELETE CASCADE,
        scorer          text NOT NULL,
        scorer_version  text NOT NULL CHECK (length(scorer_version) > 0),
        value           double precision NOT NULL
                        CHECK (value >= 0 AND value <= 1 AND value <> 'NaN'::float8),
        rationale       text NOT NULL CHECK (length(btrim(rationale)) > 0),
        low_confidence  boolean NOT NULL,
        details         jsonb NOT NULL DEFAULT '{}',
        created_at      timestamptz NOT NULL DEFAULT now(),
        UNIQUE (turn_id, scorer, scorer_version)
    );
    CREATE INDEX scores_turn ON scores (turn_id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE scores;")
