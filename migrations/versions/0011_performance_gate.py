"""Separate performance evidence, reviewed cases and frozen whole-workload runs.

Revision ID: 0011
Revises: 0010
SQL-first; quality tables/decision logic retain their existing semantics.
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE perf_projects (
        project_id bigint PRIMARY KEY REFERENCES projects (id),
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE perf_records (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        project_id bigint NOT NULL REFERENCES perf_projects (project_id),
        run_id bigint,
        evidence_sha256 text NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
        payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
        contract_sha256 text CHECK (contract_sha256 ~ '^[0-9a-f]{64}$'),
        -- Every *_sha256 is recomputed from the stored JSON on each API read.
        analysis_sha256 text NOT NULL CHECK (analysis_sha256 ~ '^[0-9a-f]{64}$'),
        payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
        analysis jsonb NOT NULL CHECK (jsonb_typeof(analysis) = 'object'),
        source text NOT NULL CHECK (source IN ('owner', 'correctness')),
        created_by text NOT NULL CHECK (length(btrim(created_by)) > 0),
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (project_id, id),
        UNIQUE (project_id, evidence_sha256)
    );
    CREATE TABLE perf_cases (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        project_id bigint NOT NULL REFERENCES perf_projects (project_id),
        source_record_id bigint NOT NULL,
        state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'promoted', 'discarded')),
        contract_sha256 text NOT NULL CHECK (contract_sha256 ~ '^[0-9a-f]{64}$'),
        snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
        snapshot_sha256 text NOT NULL CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
        expected_behaviour_draft text NOT NULL,
        expected_behaviour text,
        decided_by text,
        decision_reason text,
        decided_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (project_id, id),
        UNIQUE (project_id, source_record_id),
        FOREIGN KEY (project_id, source_record_id) REFERENCES perf_records (project_id, id),
        -- A CHECK that evaluates to NULL passes, so every decided value is
        -- tested with IS NOT NULL explicitly, never only through length().
        CHECK ((state = 'pending') = (decided_at IS NULL)),
        CHECK (state <> 'pending'
            OR (decided_by IS NULL AND decision_reason IS NULL AND expected_behaviour IS NULL)),
        CHECK (state = 'pending'
            OR (decided_by IS NOT NULL AND length(btrim(decided_by)) > 0
                AND decision_reason IS NOT NULL AND length(btrim(decision_reason)) > 0)),
        CHECK (state <> 'promoted'
            OR (expected_behaviour IS NOT NULL AND length(btrim(expected_behaviour)) > 0))
    );
    CREATE UNIQUE INDEX perf_cases_active_contract ON perf_cases (project_id, contract_sha256)
        WHERE state IN ('pending', 'promoted');
    CREATE TABLE perf_runs (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        project_id bigint NOT NULL REFERENCES perf_projects (project_id),
        case_id bigint,
        record_id bigint,
        k integer NOT NULL DEFAULT 3 CHECK (k = 3),
        min_passes integer NOT NULL DEFAULT 2 CHECK (min_passes = 2),
        snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
        snapshot_sha256 text NOT NULL CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
        state text NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'passed', 'regressed', 'error')),
        exit_code integer CHECK (exit_code IN (0, 1, 2)),
        result jsonb,
        -- ADR-022 lines 306-308: Ollama-only residency_changed (exit 1) is stored
        -- apart from whole-GPU vram_envelope_exceeded (suspicion, exit 2). NULL
        -- means not evaluated (running, empty suite, unreadable evidence).
        residency_changed boolean,
        vram_envelope_exceeded boolean,
        created_by text NOT NULL CHECK (length(btrim(created_by)) > 0),
        created_at timestamptz NOT NULL DEFAULT now(),
        finished_at timestamptz,
        UNIQUE (project_id, id),
        UNIQUE (project_id, record_id),
        FOREIGN KEY (project_id, case_id) REFERENCES perf_cases (project_id, id),
        FOREIGN KEY (project_id, record_id) REFERENCES perf_records (project_id, id),
        CHECK ((state = 'running') = (finished_at IS NULL)),
        -- IS NOT DISTINCT FROM keeps a NULL exit code from making this CHECK NULL (= accepted).
        CHECK ((state = 'running' AND exit_code IS NULL AND result IS NULL)
            OR (state = 'passed' AND exit_code IS NOT DISTINCT FROM 0 AND result IS NOT NULL)
            OR (state = 'regressed' AND exit_code IS NOT DISTINCT FROM 1 AND result IS NOT NULL)
            OR (state = 'error' AND exit_code IS NOT DISTINCT FROM 2 AND result IS NOT NULL)),
        CHECK (state <> 'running' OR case_id IS NOT NULL),
        -- Only imported evidence can pass or regress a run; empty suites are errors.
        CHECK (state NOT IN ('passed', 'regressed') OR record_id IS NOT NULL),
        CHECK (state <> 'running' OR (residency_changed IS NULL AND vram_envelope_exceeded IS NULL)),
        -- A pass or regression had no environment issue, so both streams were evaluated.
        CHECK (state NOT IN ('passed', 'regressed')
            OR (residency_changed IS NOT NULL AND vram_envelope_exceeded IS NOT NULL)),
        CHECK (state <> 'passed' OR (residency_changed IS FALSE AND vram_envelope_exceeded IS FALSE))
    );
    ALTER TABLE perf_records ADD FOREIGN KEY (project_id, run_id) REFERENCES perf_runs (project_id, id);
    CREATE INDEX perf_records_project ON perf_records (project_id, id);
    CREATE INDEX perf_cases_project ON perf_cases (project_id, state, id);
    CREATE INDEX perf_runs_project ON perf_runs (project_id, id);

    CREATE FUNCTION perf_record_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'performance evidence is append-only';
    END;
    $$;
    CREATE TRIGGER perf_records_immutable BEFORE UPDATE OR DELETE ON perf_records
        FOR EACH ROW EXECUTE FUNCTION perf_record_immutable();

    CREATE FUNCTION perf_case_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
        decision text[] := ARRAY['state','expected_behaviour','decided_by','decision_reason','decided_at'];
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'performance cases are retained';
        END IF;
        IF OLD.state <> 'pending' OR NEW.state = 'pending'
            OR (to_jsonb(NEW) - decision) IS DISTINCT FROM (to_jsonb(OLD) - decision) THEN
            RAISE EXCEPTION 'performance case snapshot/decision is immutable';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER perf_cases_immutable BEFORE UPDATE OR DELETE ON perf_cases
        FOR EACH ROW EXECUTE FUNCTION perf_case_immutable();

    CREATE FUNCTION perf_run_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
        decision text[] := ARRAY['state','exit_code','result','record_id','finished_at',
                                 'residency_changed','vram_envelope_exceeded'];
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'performance runs are retained';
        END IF;
        IF OLD.state <> 'running' OR NEW.state = 'running'
            OR (to_jsonb(NEW) - decision) IS DISTINCT FROM (to_jsonb(OLD) - decision) THEN
            RAISE EXCEPTION 'performance run snapshot/final decision is immutable';
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER perf_runs_immutable BEFORE UPDATE OR DELETE ON perf_runs
        FOR EACH ROW EXECUTE FUNCTION perf_run_immutable();

    -- A separate project, not merely a separate endpoint, is required by ADR-022 v1.
    -- Enrollment and quality writes exclude each other on the project row:
    -- enrollment takes FOR UPDATE; quality writes take only FOR KEY SHARE, the
    -- lock their foreign-key check already takes, so they never wait for one
    -- another, only for an in-progress enrollment. After a lock wait, the next
    -- statement sees the other transaction's committed row because Ledger runs
    -- READ COMMITTED (each plpgsql statement takes a fresh snapshot); stronger
    -- isolation levels would need a different design.
    CREATE FUNCTION perf_project_isolation() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_TABLE_NAME = 'perf_projects' THEN
            PERFORM 1 FROM projects WHERE id = NEW.project_id FOR UPDATE;
            IF EXISTS (SELECT 1 FROM traces WHERE project_id = NEW.project_id)
                OR EXISTS (SELECT 1 FROM eval_runs WHERE project_id = NEW.project_id)
                OR NOT (SELECT store_content FROM projects WHERE id = NEW.project_id) THEN
                RAISE check_violation
                    USING MESSAGE = 'performance requires a separate content-storing project',
                    CONSTRAINT = 'perf_project_isolation';
            END IF;
        ELSE
            PERFORM 1 FROM projects WHERE id = NEW.project_id FOR KEY SHARE;
            IF EXISTS (SELECT 1 FROM perf_projects WHERE project_id = NEW.project_id) THEN
                RAISE check_violation
                    USING MESSAGE = 'quality writes require a separate project from performance',
                    CONSTRAINT = 'perf_project_isolation';
            END IF;
        END IF;
        RETURN NEW;
    END;
    $$;
    CREATE TRIGGER perf_project_enrollment BEFORE INSERT ON perf_projects
        FOR EACH ROW EXECUTE FUNCTION perf_project_isolation();
    CREATE TRIGGER traces_perf_isolation BEFORE INSERT OR UPDATE ON traces
        FOR EACH ROW EXECUTE FUNCTION perf_project_isolation();
    CREATE TRIGGER eval_runs_perf_isolation BEFORE INSERT OR UPDATE ON eval_runs
        FOR EACH ROW EXECUTE FUNCTION perf_project_isolation();
    """)


def downgrade() -> None:
    op.execute("""
    DROP TRIGGER eval_runs_perf_isolation ON eval_runs;
    DROP TRIGGER traces_perf_isolation ON traces;
    DROP TRIGGER perf_project_enrollment ON perf_projects;
    DROP FUNCTION perf_project_isolation();
    ALTER TABLE perf_records DROP CONSTRAINT perf_records_project_id_run_id_fkey;
    DROP TABLE perf_runs;
    DROP TABLE perf_cases;
    DROP TABLE perf_records;
    DROP TABLE perf_projects;
    DROP FUNCTION perf_run_immutable();
    DROP FUNCTION perf_case_immutable();
    DROP FUNCTION perf_record_immutable();
    """)
