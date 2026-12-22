"""Key roles (ADR-024): the agent's key and the CI key cannot approve a regression case."""

import psycopg
import pytest
from conftest import make_client, make_project

from ledger import admin
from ledger.auth import ROLES, Identity, create_api_key, verify_key

# One representative request per route: (method, path, scopes that open it). The bodies are deliberately
# empty: an allowed role gets past the role check to a 404/422/200, a refused one gets 403.
ROUTES = [
    ("POST", "/v1/traces", {"ingest"}),
    ("GET", "/v1/stats", {"read"}),
    ("GET", f"/v1/turns/{'0' * 64}", {"read"}),
    ("GET", "/v1/audit", {"read"}),
    ("GET", "/v1/regressions", {"read"}),
    ("GET", "/v1/regressions/pending", {"read"}),
    ("GET", "/v1/regressions/1", {"read"}),
    ("POST", "/v1/regressions/1/promote", {"review"}),
    ("POST", "/v1/regressions/1/discard", {"review"}),
    ("POST", "/v1/eval-runs", {"gate"}),
    ("POST", "/v1/eval-runs/1/results", {"gate"}),
    ("GET", "/v1/eval-runs", {"gate", "read"}),
    ("GET", "/v1/eval-runs/1", {"gate", "read"}),
    ("POST", "/v1/perf/records", {"gate"}),
    ("GET", "/v1/perf/records/1", {"gate", "read"}),
    ("GET", "/v1/perf/cases", {"gate", "read"}),
    ("GET", "/v1/perf/cases/1", {"gate", "read"}),
    ("POST", "/v1/perf/cases/1/promote", {"review"}),
    ("POST", "/v1/perf/cases/1/discard", {"review"}),
    ("POST", "/v1/perf/runs", {"gate"}),
    ("GET", "/v1/perf/runs/1", {"gate", "read"}),
    ("GET", "/v1/perf/diff/1/2", {"gate", "read"}),
]


def _key(db_url, pid, role):
    with psycopg.connect(db_url) as conn:
        return create_api_key(conn, pid, f"{role}-key", role)


def test_every_route_is_open_to_exactly_the_roles_that_need_it(db_url):
    pid, _ = make_project(db_url, "demo")
    with make_client(db_url) as client:
        for role, scopes in ROLES.items():
            headers = {"Authorization": f"Bearer {_key(db_url, pid, role)}"}
            for method, path, needed in ROUTES:
                r = client.request(method, path, headers=headers, json={} if method == "POST" else None)
                refused = r.status_code == 403
                assert refused == scopes.isdisjoint(needed), (role, method, path, r.status_code, r.text)
                if refused:
                    detail = r.json()["detail"]
                    assert detail["error"] == "role_not_allowed" and detail["role"] == role


def test_the_route_table_above_is_complete(db_url):
    """A new /v1 route must be added to ROUTES, so its access is always a decision."""
    with make_client(db_url) as client:
        schema = client.get("/openapi.json").json()["paths"]
    served = {(m.upper(), path) for path, ops in schema.items() if path.startswith("/v1") for m in ops}
    assert len(served) == len(ROUTES), sorted(served)


def test_roles_cover_only_known_scopes_and_only_people_can_review():
    assert set().union(*ROLES.values()) == {"ingest", "gate", "read", "review"}
    assert {role for role, scopes in ROLES.items() if "review" in scopes} == {"full", "reviewer"}


def test_an_unknown_role_can_do_nothing():
    assert not Identity(1, 1, "p", "k", True, "root").may("ingest", "gate", "read", "review")


def test_postgres_refuses_an_unknown_role(db_url):
    pid, _ = make_project(db_url, "demo")
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        create_api_key(conn, pid, "x", "root")


def test_keys_made_before_roles_existed_keep_full_access(db_url):
    pid, _ = make_project(db_url, "demo")
    with psycopg.connect(db_url) as conn:
        key = create_api_key(conn, pid, "older")
        conn.execute("UPDATE api_keys SET role = DEFAULT WHERE label = 'older'")
        assert verify_key(conn, key).role == "full"


def test_cli_issues_a_role_and_warns_about_full_keys(db_url, capsys, monkeypatch):
    monkeypatch.setenv("LEDGER_DATABASE_URL", db_url)
    assert admin.main(["create-project", "demo"]) == 0
    capsys.readouterr()
    assert admin.main(["issue-key", "demo", "gate", "--role", "ci", "--reason", "FAKE"]) == 0
    out = capsys.readouterr()
    assert "full key" not in out.err
    with psycopg.connect(db_url) as conn:
        assert verify_key(conn, out.out.strip()).role == "ci"
        details = conn.execute("SELECT details FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert details["role"] == "ci"
    assert admin.main(["issue-key", "demo", "boss", "--reason", "FAKE"]) == 0
    assert "--role ci" in capsys.readouterr().err
    assert admin.main(["list-keys", "demo"]) == 0
    assert "gate\tci\t" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        admin.main(["issue-key", "demo", "bad", "--role", "root", "--reason", "FAKE"])
