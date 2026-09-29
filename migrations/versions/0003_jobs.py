"""Jobs: the Postgres-backed queue (ADR-007).

Revision ID: 0003
Revises: 0002
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
A job is (turn, scorer). States: queued -> running -> done | dead. A claim is a lease:
locked_by + attempts is the fencing token for complete/fail.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE jobs (
        id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        turn_id       text NOT NULL REFERENCES turns (turn_id) ON DELETE CASCADE,
        scorer        text NOT NULL CHECK (scorer ~ '^[a-z][a-z0-9_]{0,63}$'),
        state         text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'done', 'dead')),
        attempts      integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        max_attempts  integer NOT NULL CHECK (max_attempts > 0),
        visible_at    timestamptz NOT NULL DEFAULT now(),
        locked_by     text,
        locked_at     timestamptz,
        last_error    text,
        created_at    timestamptz NOT NULL DEFAULT now(),
        updated_at    timestamptz NOT NULL DEFAULT now(),
        UNIQUE (turn_id, scorer),
        CHECK ((state = 'running') = (locked_by IS NOT NULL AND locked_at IS NOT NULL))
    );
    CREATE INDEX jobs_claimable ON jobs (id) WHERE state = 'queued';
    CREATE INDEX jobs_leased ON jobs (locked_at) WHERE state = 'running';
    CREATE INDEX api_keys_prefix ON api_keys (key_prefix);
    """)


def downgrade() -> None:
    op.execute("""
    DROP INDEX api_keys_prefix;
    DROP TABLE jobs;
    """)
