"""Projects, API keys, traces, turns, counters.

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
Security boundary (vault, still load-bearing): content is stored only when the project opts in
(projects.store_content); otherwise a turn keeps metadata only, enforced by a CHECK.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE projects (
        id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        name          text NOT NULL UNIQUE CHECK (name ~ '^[a-z0-9][a-z0-9_-]{0,63}$'),
        store_content boolean NOT NULL DEFAULT false,
        created_at    timestamptz NOT NULL DEFAULT now()
    );

    CREATE TABLE api_keys (
        id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        project_id  bigint NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
        label       text NOT NULL CHECK (length(label) BETWEEN 1 AND 100),
        key_prefix  text NOT NULL,
        key_hash    bytea NOT NULL UNIQUE CHECK (length(key_hash) = 32),
        created_at  timestamptz NOT NULL DEFAULT now(),
        revoked_at  timestamptz,
        UNIQUE (project_id, label)
    );

    CREATE TABLE traces (
        project_id      bigint NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
        trace_id        text NOT NULL CHECK (trace_id ~ '^[A-Za-z0-9._:-]{1,200}$'),
        payload_sha256  bytea NOT NULL CHECK (length(payload_sha256) = 32),
        agent           text,
        metadata        jsonb NOT NULL DEFAULT '{}',
        turn_count      integer NOT NULL CHECK (turn_count > 0),
        received_at     timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (project_id, trace_id)
    );

    CREATE TABLE turns (
        turn_id            text PRIMARY KEY CHECK (turn_id ~ '^[0-9a-f]{64}$'),
        project_id         bigint NOT NULL,
        trace_id           text NOT NULL,
        turn_index         integer NOT NULL CHECK (turn_index >= 0),
        content_stored     boolean NOT NULL,
        input              text,
        output             text,
        retrieved_context  jsonb,
        tool_calls         jsonb,
        tool_calls_meta    jsonb NOT NULL DEFAULT '[]',
        tools_declared     jsonb NOT NULL DEFAULT '[]',
        agent_model        text,
        expected_min_steps integer CHECK (expected_min_steps IS NULL OR expected_min_steps > 0),
        metadata           jsonb NOT NULL DEFAULT '{}',
        created_at         timestamptz NOT NULL DEFAULT now(),
        UNIQUE (project_id, trace_id, turn_index),
        FOREIGN KEY (project_id, trace_id) REFERENCES traces (project_id, trace_id) ON DELETE CASCADE,
        CONSTRAINT metadata_only_has_no_content CHECK (
            content_stored
            OR (input IS NULL AND output IS NULL AND retrieved_context IS NULL AND tool_calls IS NULL)
        )
    );

    CREATE TABLE counters (
        name   text PRIMARY KEY,
        value  bigint NOT NULL DEFAULT 0
    );
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE counters;
    DROP TABLE turns;
    DROP TABLE traces;
    DROP TABLE api_keys;
    DROP TABLE projects;
    """)
