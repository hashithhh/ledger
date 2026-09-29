"""Cases (candidate -> promoted regression cases) and the append-only audit log.

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-30

SQL-first: raw SQL through op.execute only.
- A case is a snapshot of a failing turn for one scorer. It is promoted only by a human decision
  that records who, when and why, and only with a non-blank expected behaviour (vault 3.2, ADR-001).
  The judge's failure rationale is kept separately as the draft the reviewer edits.
- Composite foreign keys keep a case, its turn and its duplicate-of target inside one project.
- audit_log rows cannot be updated or deleted (row trigger). TRUNCATE stays possible for an
  operator resetting a database; it is not reachable from the API.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE turns ADD CONSTRAINT turns_project_turn UNIQUE (project_id, turn_id);

    CREATE TABLE cases (
        id                        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        project_id                bigint NOT NULL REFERENCES projects (id),
        turn_id                   text NOT NULL,
        scorer                    text NOT NULL CHECK (scorer ~ '^[a-z][a-z0-9_]{0,63}$'),
        scorer_version            text NOT NULL CHECK (length(scorer_version) > 0),
        score_id                  bigint NOT NULL REFERENCES scores (id),
        score_value               double precision NOT NULL CHECK (
                                      score_value >= 0 AND score_value <= 1 AND score_value <> 'NaN'::float8
                                  ),
        threshold                 double precision NOT NULL
                                  CHECK (threshold > 0 AND threshold <= 1 AND threshold <> 'NaN'::float8),
        state                     text NOT NULL DEFAULT 'pending'
                                  CHECK (state IN ('pending', 'promoted', 'discarded', 'duplicate')),
        snapshot                  jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
        expected_behaviour_draft  text NOT NULL,
        expected_behaviour        text,
        signature                 text,
        duplicate_of              bigint,
        decided_by                text,
        decided_at                timestamptz,
        decision_reason           text,
        created_at                timestamptz NOT NULL DEFAULT now(),
        UNIQUE (project_id, id),
        UNIQUE (turn_id, scorer),
        FOREIGN KEY (project_id, turn_id) REFERENCES turns (project_id, turn_id),
        FOREIGN KEY (project_id, duplicate_of) REFERENCES cases (project_id, id),
        CONSTRAINT promoted_needs_expected_behaviour CHECK (
            state <> 'promoted' OR length(btrim(coalesce(expected_behaviour, ''))) > 0
        ),
        CONSTRAINT decision_is_recorded CHECK (
            CASE WHEN state = 'pending'
                 THEN decided_at IS NULL AND decided_by IS NULL AND decision_reason IS NULL
                 ELSE decided_at IS NOT NULL
                      AND length(btrim(coalesce(decided_by, ''))) > 0
                      AND length(btrim(coalesce(decision_reason, ''))) > 0
            END
        ),
        CONSTRAINT duplicate_has_original CHECK ((state = 'duplicate') = (duplicate_of IS NOT NULL)),
        CONSTRAINT not_own_duplicate CHECK (duplicate_of IS NULL OR duplicate_of <> id)
    );
    CREATE INDEX cases_pending ON cases (project_id, created_at) WHERE state = 'pending';

    CREATE TABLE audit_log (
        id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        project_id    bigint NOT NULL REFERENCES projects (id),
        actor         text NOT NULL CHECK (length(btrim(actor)) > 0),
        actor_key_id  bigint REFERENCES api_keys (id),
        action        text NOT NULL CHECK (action ~ '^[a-z][a-z_]*\\.[a-z][a-z_]*$'),
        subject       text NOT NULL CHECK (length(btrim(subject)) > 0),
        reason        text NOT NULL CHECK (length(btrim(reason)) > 0),
        details       jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(details) = 'object'),
        created_at    timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX audit_log_project_time ON audit_log (project_id, created_at);

    CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'audit_log is append-only (% refused)', TG_OP;
    END;
    $$;
    CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
        FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE audit_log;
    DROP FUNCTION audit_log_append_only();
    DROP TABLE cases;
    ALTER TABLE turns DROP CONSTRAINT turns_project_turn;
    """)
