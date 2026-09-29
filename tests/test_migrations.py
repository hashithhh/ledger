"""Migrations: SQL-first Alembic, one head, clean upgrade/downgrade round trip on a real Postgres."""

import re

import psycopg
from alembic import command
from alembic.script import ScriptDirectory
from conftest import ROOT, alembic_cfg, app_tables


def _revision(url: str) -> str | None:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    return row[0] if row else None


def test_single_head():
    heads = ScriptDirectory.from_config(alembic_cfg("postgresql://unused/x")).get_heads()
    assert len(heads) == 1, heads


def test_upgrade_head_downgrade_base_round_trip(fresh_db_url):
    cfg = alembic_cfg(fresh_db_url)
    head = ScriptDirectory.from_config(cfg).get_current_head()

    command.upgrade(cfg, "head")
    assert _revision(fresh_db_url) == head
    tables_at_head = app_tables(fresh_db_url)

    command.downgrade(cfg, "base")
    assert _revision(fresh_db_url) is None
    assert app_tables(fresh_db_url) == []

    command.upgrade(cfg, "head")  # re-applies cleanly after a full downgrade
    assert _revision(fresh_db_url) == head
    assert app_tables(fresh_db_url) == tables_at_head


def test_migrations_are_sql_first():
    """No ORM or schema-builder calls: every migration is raw SQL through op.execute."""
    banned = re.compile(r"op\.(create_table|add_column|drop_table|create_index|alter_column)|sa\.Column")
    for path in sorted((ROOT / "migrations" / "versions").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert not banned.search(text), f"{path.name} uses a schema builder; use op.execute(SQL)"
        assert "def upgrade" in text and "def downgrade" in text, path.name
