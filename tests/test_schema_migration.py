"""Schema constraints enforced by Postgres itself (not only by application code)."""

import psycopg
import pytest


def _project(conn, name="demo", store_content=True):
    return conn.execute(
        "INSERT INTO projects (name, store_content) VALUES (%s, %s) RETURNING id", (name, store_content)
    ).fetchone()[0]


def test_expected_tables_exist(db_url):
    with psycopg.connect(db_url) as conn:
        names = {
            r[0]
            for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
        }
    assert {"projects", "api_keys", "traces", "turns", "counters"} <= names


@pytest.mark.parametrize("bad", ["", "UPPER", "has space", "-lead", "x" * 65])
def test_project_name_constraint(db_url, bad):
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        _project(conn, bad)


def test_projects_default_to_metadata_only(db_url):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute("INSERT INTO projects (name) VALUES ('meta') RETURNING id").fetchone()[0]
        assert conn.execute("SELECT store_content FROM projects WHERE id = %s", (pid,)).fetchone()[0] is False


def test_turn_id_must_be_hex64(db_url):
    with psycopg.connect(db_url) as conn:
        pid = _project(conn)
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, 't', %s, 1)",
            (pid, b"\x00" * 32),
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored) "
                "VALUES ('not-hex', %s, 't', 0, true)",
                (pid,),
            )


def test_metadata_only_turn_cannot_hold_content(db_url):
    with psycopg.connect(db_url) as conn:
        pid = _project(conn)
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, 't', %s, 1)",
            (pid, b"\x00" * 32),
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, output) "
                "VALUES (%s, %s, 't', 0, false, 'leaked content')",
                ("a" * 64, pid),
            )


def test_one_turn_per_position(db_url):
    with psycopg.connect(db_url) as conn:
        pid = _project(conn)
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, 't', %s, 2)",
            (pid, b"\x00" * 32),
        )
        ins = (
            "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored) "
            "VALUES (%s, %s, 't', 0, true)"
        )
        conn.execute(ins, ("a" * 64, pid))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(ins, ("b" * 64, pid))
