"""Admin bootstrap (vault 1.5): create a project, issue / revoke / list keys, all audited.

The admin CLI talks to Postgres directly (it is how the first key comes to exist); the `ledger`
CLI stays a thin HTTP client. Admin actions are attributed to the reserved actor `admin:cli`,
which no key label can take, so an API key can never impersonate the operator in the audit log.
"""

import psycopg
import pytest

from ledger import admin
from ledger.auth import verify_key


def _audit_rows(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute(
            "SELECT actor, action, subject, reason, details FROM audit_log ORDER BY id"
        ).fetchall()


def test_create_project_defaults_to_metadata_only(db_url):
    with psycopg.connect(db_url) as conn:
        pid = admin.create_project(conn, "demo")
        assert conn.execute("SELECT store_content FROM projects WHERE id = %s", (pid,)).fetchone()[0] is False
        pid2 = admin.create_project(conn, "withcontent", store_content=True)
        assert conn.execute("SELECT store_content FROM projects WHERE id = %s", (pid2,)).fetchone()[0] is True


def test_create_project_is_audited(db_url):
    with psycopg.connect(db_url) as conn:
        admin.create_project(conn, "demo", store_content=True)
    ((actor, action, subject, reason, details),) = _audit_rows(db_url)
    assert (actor, action, subject) == ("admin:cli", "project.create", "project:demo")
    assert reason and details == {"store_content": True, "content": "forever"}


def test_duplicate_project_is_a_clear_error(db_url):
    with psycopg.connect(db_url) as conn:
        admin.create_project(conn, "demo")
        with pytest.raises(admin.AdminError, match="already exists"):
            admin.create_project(conn, "demo")


def test_issue_key_returns_a_working_key_once_and_audits_without_the_secret(db_url):
    with psycopg.connect(db_url) as conn:
        admin.create_project(conn, "demo")
        key = admin.issue_key(conn, "demo", "ci", reason="FAKE: CI gate")
        ident = verify_key(conn, key)
    assert ident is not None and (ident.project_name, ident.label) == ("demo", "ci")
    actor, action, subject, reason, details = _audit_rows(db_url)[-1]
    assert (actor, action, subject, reason) == ("admin:cli", "key.create", "key:ci", "FAKE: CI gate")
    assert key not in repr(details) and key.split("_")[2] not in repr(details)
    assert details == {"key_prefix": key.split("_")[1], "role": "full"}


@pytest.mark.parametrize("label", ["", "admin:cli", "Has Space", "UPPER", "-lead", "x" * 65, "a/b"])
def test_key_labels_are_restricted(db_url, label):
    with psycopg.connect(db_url) as conn:
        admin.create_project(conn, "demo")
        with pytest.raises(admin.AdminError, match="label"):
            admin.issue_key(conn, "demo", label, reason="FAKE")


def test_label_charset_is_enforced_by_postgres_too(db_url):
    with psycopg.connect(db_url) as conn:
        pid = admin.create_project(conn, "demo")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO api_keys (project_id, label, key_prefix, key_hash) "
                "VALUES (%s, 'admin:cli', 'x', %s)",
                (pid, b"\x01" * 32),
            )


def test_issue_key_for_unknown_project_fails(db_url):
    with psycopg.connect(db_url) as conn, pytest.raises(admin.AdminError, match="no project"):
        admin.issue_key(conn, "missing", "ci", reason="FAKE")


def test_label_is_unique_per_project_forever(db_url):
    """A revoked label is not reused: audit rows keep pointing at one key."""
    with psycopg.connect(db_url) as conn:
        admin.create_project(conn, "demo")
        admin.issue_key(conn, "demo", "ci", reason="FAKE")
        admin.revoke_key(conn, "demo", "ci", reason="FAKE: rotated")
        with pytest.raises(admin.AdminError, match="already exists"):
            admin.issue_key(conn, "demo", "ci", reason="FAKE")


def test_revoke_key_stops_it_working_and_requires_a_reason(db_url):
    with psycopg.connect(db_url) as conn:
        admin.create_project(conn, "demo")
        key = admin.issue_key(conn, "demo", "ci", reason="FAKE")
        with pytest.raises(admin.AdminError, match="reason"):
            admin.revoke_key(conn, "demo", "ci", reason="  ")
        admin.revoke_key(conn, "demo", "ci", reason="FAKE: leaked in a log")
        assert verify_key(conn, key) is None
        with pytest.raises(admin.AdminError, match="already revoked"):
            admin.revoke_key(conn, "demo", "ci", reason="FAKE")
    actor, action, subject, reason, _ = _audit_rows(db_url)[-1]
    assert (actor, action, subject, reason) == ("admin:cli", "key.revoke", "key:ci", "FAKE: leaked in a log")


def test_list_keys_never_exposes_hashes(db_url):
    with psycopg.connect(db_url) as conn:
        admin.create_project(conn, "demo")
        key = admin.issue_key(conn, "demo", "ci", reason="FAKE")
        admin.issue_key(conn, "demo", "reviewer", reason="FAKE")
        admin.revoke_key(conn, "demo", "reviewer", reason="FAKE")
        rows = admin.list_keys(conn, "demo")
    assert [(r["label"], r["revoked"]) for r in rows] == [("ci", False), ("reviewer", True)]
    assert rows[0]["key_prefix"] == key.split("_")[1]
    assert all(set(r) == {"label", "key_prefix", "created_at", "revoked", "role"} for r in rows)


def test_cli_prints_the_key_once_to_stdout(db_url, capsys, monkeypatch):
    monkeypatch.setenv("LEDGER_DATABASE_URL", db_url)
    assert admin.main(["create-project", "demo", "--store-content"]) == 0
    assert admin.main(["issue-key", "demo", "ci", "--reason", "FAKE: CI"]) == 0
    out, err = capsys.readouterr()
    keys = [line for line in out.splitlines() if line.startswith("ldg_")]
    assert len(keys) == 1 and "shown once" in err
    with psycopg.connect(db_url) as conn:
        assert verify_key(conn, keys[0]).label == "ci"


def test_cli_errors_exit_2_with_a_message(db_url, capsys, monkeypatch):
    monkeypatch.setenv("LEDGER_DATABASE_URL", db_url)
    assert admin.main(["issue-key", "missing", "ci", "--reason", "FAKE"]) == 2
    assert "no project" in capsys.readouterr().err
