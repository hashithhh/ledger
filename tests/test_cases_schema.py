"""cases + audit_log: the invariants Postgres itself enforces (vault 1.3, 3.2, 3.6; ADR-001).

- a case is promoted only with a non-blank expected behaviour written by a reviewer
- every decision (promote / discard / duplicate) records who, when and why
- a case, its turn and its duplicate-of target all belong to the same project
- audit_log is append-only: rows cannot be updated or deleted
"""

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb


def _insert(conn, table, row):
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.Identifier(c) for c in row),
        sql.SQL(", ").join(sql.Placeholder() * len(row)),
    )
    return conn.execute(query, list(row.values())).fetchone()[0]


def _seed(conn, name="demo"):
    """project -> trace -> turn -> failing score. Returns (project_id, turn_id, score_id)."""
    pid = conn.execute(
        "INSERT INTO projects (name, store_content) VALUES (%s, true) RETURNING id", (name,)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, 't', %s, 1)",
        (pid, b"\x00" * 32),
    )
    tid = {"demo": "d" * 64, "other": "e" * 64}[name]
    conn.execute(
        "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, input, output) "
        "VALUES (%s, %s, 't', 0, true, 'FAKE q', 'FAKE a')",
        (tid, pid),
    )
    sid = conn.execute(
        "INSERT INTO scores (turn_id, scorer, scorer_version, value, rationale, low_confidence) "
        "VALUES (%s, 'task_completion', 'llm-task_completion/v1', 0.1, 'FAKE: did not answer', false) "
        "RETURNING id",
        (tid,),
    ).fetchone()[0]
    return pid, tid, sid


def _case(conn, pid, tid, sid, **cols):
    row = {
        "project_id": pid,
        "turn_id": tid,
        "scorer": "task_completion",
        "scorer_version": "llm-task_completion/v1",
        "score_id": sid,
        "score_value": 0.1,
        "threshold": 0.5,
        "snapshot": Jsonb({"input": "FAKE q", "output": "FAKE a"}),
        "expected_behaviour_draft": "FAKE: did not answer",
    }
    row.update(cols)
    return _insert(conn, "cases", row)


def _decided(state, **extra):
    base = {"state": state, "decided_by": "reviewer-key", "decided_at": "2026-09-30T00:00:00Z",
            "decision_reason": "FAKE reason"}  # fmt: skip
    base.update(extra)
    return base


def test_tables_exist(db_url):
    with psycopg.connect(db_url) as conn:
        names = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    assert {"cases", "audit_log"} <= names


def test_new_case_is_pending_with_a_prefilled_draft(db_url):
    with psycopg.connect(db_url) as conn:
        cid = _case(conn, *_seed(conn))
        state, draft, final = conn.execute(
            "SELECT state, expected_behaviour_draft, expected_behaviour FROM cases WHERE id = %s", (cid,)
        ).fetchone()
    assert (state, draft, final) == ("pending", "FAKE: did not answer", None)


def test_unknown_state_rejected(db_url):
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _case(conn, *_seed(conn), **_decided("approved"))


@pytest.mark.parametrize("expected", [None, "", "   "])
def test_promotion_requires_expected_behaviour(db_url, expected):
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _case(conn, *_seed(conn), **_decided("promoted", expected_behaviour=expected))


def test_promotion_with_expected_behaviour_is_accepted(db_url):
    with psycopg.connect(db_url) as conn:
        cid = _case(
            conn, *_seed(conn), **_decided("promoted", expected_behaviour="FAKE: answers from context")
        )
        assert conn.execute("SELECT state FROM cases WHERE id = %s", (cid,)).fetchone()[0] == "promoted"


@pytest.mark.parametrize("missing", ["decided_by", "decided_at", "decision_reason"])
@pytest.mark.parametrize("state", ["promoted", "discarded"])
def test_a_decision_records_who_when_why(db_url, state, missing):
    cols = _decided(state, expected_behaviour="FAKE: expected")
    cols[missing] = None
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _case(conn, *_seed(conn), **cols)


def test_blank_decision_reason_rejected(db_url):
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _case(conn, *_seed(conn), **_decided("discarded", decision_reason="  "))


def test_pending_case_cannot_carry_a_decision(db_url):
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _case(conn, *_seed(conn), decided_at="2026-09-30T00:00:00Z")


def test_one_case_per_turn_and_scorer(db_url):
    with psycopg.connect(db_url) as conn:
        seeded = _seed(conn)
        _case(conn, *seeded)
        with pytest.raises(psycopg.errors.UniqueViolation):
            _case(conn, *seeded)


def test_duplicate_state_iff_duplicate_of(db_url):
    with psycopg.connect(db_url) as conn:
        pid, tid, sid = _seed(conn)
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            _case(conn, pid, tid, sid, **_decided("duplicate"))  # duplicate without an original
        original = _case(conn, pid, tid, sid)
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            _case(conn, pid, tid, sid, scorer="groundedness", duplicate_of=original)  # pending + duplicate_of
        dup = _case(
            conn, pid, tid, sid, scorer="groundedness", **_decided("duplicate", duplicate_of=original)
        )
        assert conn.execute("SELECT duplicate_of FROM cases WHERE id = %s", (dup,)).fetchone()[0] == original


def test_case_cannot_duplicate_itself(db_url):
    with psycopg.connect(db_url) as conn:
        cid = _case(conn, *_seed(conn))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "UPDATE cases SET state = 'duplicate', decided_by = 'dedup', decided_at = now(), "
                "decision_reason = 'FAKE', duplicate_of = id WHERE id = %s",
                (cid,),
            )


def test_case_turn_must_belong_to_the_case_project(db_url):
    with psycopg.connect(db_url) as conn:
        _, tid, sid = _seed(conn, "demo")
        other_pid, _, _ = _seed(conn, "other")
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            _case(conn, other_pid, tid, sid)


def test_duplicate_of_must_be_in_the_same_project(db_url):
    with psycopg.connect(db_url) as conn:
        demo = _seed(conn, "demo")
        other = _seed(conn, "other")
        demo_case = _case(conn, *demo)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            _case(conn, *other, **_decided("duplicate", duplicate_of=demo_case))


@pytest.mark.parametrize("col,value", [("score_value", 1.5), ("threshold", 0.0), ("threshold", 1.2)])
def test_score_value_and_threshold_bounds(db_url, col, value):
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _case(conn, *_seed(conn), **{col: value})


def test_snapshot_must_be_an_object(db_url):
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _case(conn, *_seed(conn), snapshot=Jsonb(["not", "an", "object"]))


# --- audit_log


def _audit(conn, pid, **cols):
    row = {"project_id": pid, "actor": "reviewer-key", "action": "case.promote", "subject": "case:1",
           "reason": "FAKE: reproduces the refund bug"}  # fmt: skip
    row.update(cols)
    return _insert(conn, "audit_log", row)


def test_audit_row_records_actor_action_subject_reason_time(db_url):
    with psycopg.connect(db_url) as conn:
        pid, _, _ = _seed(conn)
        aid = _audit(conn, pid)
        row = conn.execute(
            "SELECT actor, action, subject, reason, created_at IS NOT NULL FROM audit_log WHERE id = %s",
            (aid,),
        ).fetchone()
    assert row == ("reviewer-key", "case.promote", "case:1", "FAKE: reproduces the refund bug", True)


@pytest.mark.parametrize(
    "col,value",
    [("actor", " "), ("reason", ""), ("subject", ""), ("action", "Promote"), ("action", "promote")],
)
def test_audit_row_constraints(db_url, col, value):
    with psycopg.connect(db_url) as conn:
        pid, _, _ = _seed(conn)
        with pytest.raises(psycopg.errors.CheckViolation):
            _audit(conn, pid, **{col: value})


@pytest.mark.parametrize(
    "stmt", ["UPDATE audit_log SET reason = 'rewritten'", "DELETE FROM audit_log"], ids=["update", "delete"]
)
def test_audit_log_is_append_only(db_url, stmt):
    with psycopg.connect(db_url) as conn:
        pid, _, _ = _seed(conn)
        _audit(conn, pid)
        conn.commit()
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute(stmt)
