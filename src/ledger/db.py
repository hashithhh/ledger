"""psycopg 3 connection pool. All SQL in Ledger is raw SQL through these connections."""

from __future__ import annotations

from psycopg_pool import ConnectionPool

from ledger.config import Settings


def make_pool(settings: Settings) -> ConnectionPool:
    # open=False: the API must start (and report 503) even when the database is down.
    # autocommit=True: every multi-statement write in Ledger uses an explicit conn.transaction().
    return ConnectionPool(
        settings.database_url,
        min_size=settings.pool_min,
        max_size=settings.pool_max,
        open=False,
        kwargs={"connect_timeout": 3, "autocommit": True},
        name="ledger",
    )
