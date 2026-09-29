"""Test fixtures. Every database test runs against a real Postgres, never a mock.

Set LEDGER_TEST_DATABASE_URL to a server where the user may CREATE DATABASE, e.g.
  docker run -d --name ledger-test-pg -e POSTGRES_USER=ledger -e POSTGRES_PASSWORD=ledger-test \
    -e POSTGRES_DB=ledger_test -p 127.0.0.1:55432:5432 postgres:16-alpine
  LEDGER_TEST_DATABASE_URL=postgresql://ledger:ledger-test@127.0.0.1:55432/ledger_test
Each test session creates throwaway databases and drops them afterwards.
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]


def admin_url() -> str:
    url = os.environ.get("LEDGER_TEST_DATABASE_URL")
    if not url:
        pytest.exit(
            "LEDGER_TEST_DATABASE_URL is not set: tests need a real Postgres (see tests/conftest.py)",
            returncode=2,
        )
    return url


def url_for(dbname: str) -> str:
    parts = urlsplit(admin_url())
    return urlunsplit(parts._replace(path=f"/{dbname}"))


def create_database() -> tuple[str, str]:
    name = f"ledger_t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(admin_url(), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return name, url_for(name)


def drop_database(name: str) -> None:
    with psycopg.connect(admin_url(), autocommit=True) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def alembic_cfg(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def app_tables(url: str) -> list[str]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
        ).fetchall()
    return sorted(r[0] for r in rows)


@pytest.fixture
def fresh_db_url():
    """An empty database, no migrations applied."""
    name, url = create_database()
    yield url
    drop_database(name)


@pytest.fixture(scope="session")
def migrated_db_url():
    """One database per session, migrated to head."""
    name, url = create_database()
    command.upgrade(alembic_cfg(url), "head")
    yield url
    drop_database(name)


def make_project(
    db_url: str, name: str, store_content: bool = True, label: str = "test-key"
) -> tuple[int, str]:
    """A synthetic project with one API key. Returns (project_id, plaintext key)."""
    from ledger.auth import create_api_key

    with psycopg.connect(db_url) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name, store_content) VALUES (%s, %s) RETURNING id", (name, store_content)
        ).fetchone()[0]
        key = create_api_key(conn, pid, label)
    return pid, key


def free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def live_server(app):
    """Run the app on a real localhost socket (uvicorn in a thread) for concurrency tests."""
    import threading
    import time

    import uvicorn

    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("live server did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(15)


def _app(db_url: str, **settings):
    from ledger.api.app import create_app
    from ledger.config import Settings

    return create_app(Settings(database_url=db_url, **settings))


@contextmanager
def make_client(db_url: str, **settings):
    """TestClient for an app built with custom Settings overrides."""
    from fastapi.testclient import TestClient

    with TestClient(_app(db_url, **settings)) as client:
        yield client


@pytest.fixture
def api(db_url):
    """(TestClient, api key, project name, db_url) for a content-storing synthetic project."""
    from fastapi.testclient import TestClient

    _, key = make_project(db_url, "demo", store_content=True)
    with TestClient(_app(db_url)) as client:
        yield client, key, "demo", db_url


@pytest.fixture
def api_small_body(db_url):
    from fastapi.testclient import TestClient

    _, key = make_project(db_url, "demo", store_content=True)
    with TestClient(_app(db_url, max_body_bytes=2000)) as client:
        yield client, key, "demo", db_url


@pytest.fixture
def live_api(db_url):
    """(base_url, api key, project name, db_url) served over a real socket."""
    _, key = make_project(db_url, "demo", store_content=True)
    with live_server(_app(db_url, pool_max=20)) as base_url:
        yield base_url, key, "demo", db_url


@pytest.fixture
def db_url(migrated_db_url):
    """The session database with every application table emptied before the test."""
    tables = app_tables(migrated_db_url)
    if tables:
        with psycopg.connect(migrated_db_url, autocommit=True) as conn:
            conn.execute(
                sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
                    sql.SQL(", ").join(sql.Identifier(t) for t in tables)
                )
            )
    return migrated_db_url
