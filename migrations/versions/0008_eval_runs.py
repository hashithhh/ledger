"""Eval runs: re-run the promoted suite against the agent-under-test (vault 4.1).

Revision ID: 0008
Revises: 0007
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
- eval_runs: one gate run; k attempts per case, passes needed per case (flake policy, ADR-018).
- eval_run_cases: the promoted suite as it was when the run started (a later promotion does not
  change a running gate).
- eval_run_attempts: one agent invocation per (case, attempt), stored as a turn scored by the case's
  own scorer; idempotent on (run, case, attempt) by payload fingerprint.
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE eval_runs (
        id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        project_id   bigint NOT NULL REFERENCES projects (id),
        k            integer NOT NULL CHECK (k BETWEEN 1 AND 20),
        min_passes   integer NOT NULL,
        label        text CHECK (label IS NULL OR length(label) <= 200),
        agent        text CHECK (agent IS NULL OR length(agent) <= 500),
        created_by   text NOT NULL CHECK (length(btrim(created_by)) > 0),
        state        text NOT NULL DEFAULT 'running'
                     CHECK (state IN ('running', 'passed', 'regressed', 'error')),
        summary      jsonb,
        created_at   timestamptz NOT NULL DEFAULT now(),
        finished_at  timestamptz,
        CONSTRAINT min_passes_within_k CHECK (min_passes BETWEEN 1 AND k),
        CONSTRAINT finished_iff_decided CHECK ((state = 'running') = (finished_at IS NULL))
    );
    CREATE INDEX eval_runs_project ON eval_runs (project_id, id);

    CREATE TABLE eval_run_cases (
        run_id              bigint NOT NULL REFERENCES eval_runs (id),
        case_id             bigint NOT NULL REFERENCES cases (id),
        scorer              text NOT NULL,
        threshold           double precision NOT NULL,
        input               text,
        expected_behaviour  text NOT NULL,
        PRIMARY KEY (run_id, case_id)
    );

    CREATE TABLE eval_run_attempts (
        run_id          bigint NOT NULL,
        case_id         bigint NOT NULL,
        attempt         integer NOT NULL CHECK (attempt >= 1),
        turn_id         text NOT NULL REFERENCES turns (turn_id),
        agent_error     text,
        payload_sha256  bytea NOT NULL CHECK (length(payload_sha256) = 32),
        created_at      timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (run_id, case_id, attempt),
        FOREIGN KEY (run_id, case_id) REFERENCES eval_run_cases (run_id, case_id)
    );
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE eval_run_attempts;
    DROP TABLE eval_run_cases;
    DROP TABLE eval_runs;
    """)
