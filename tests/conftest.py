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
