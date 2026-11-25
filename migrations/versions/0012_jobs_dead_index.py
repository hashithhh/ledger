"""Partial index on dead jobs, so the scrape-time queue-depth gauge never scans the whole table.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-25

SQL-first. `queued` and `running` already have partial indexes (0003: jobs_claimable,
jobs_leased); `done` rows accumulate without bound and are not part of the gauge. With this index
the three counts the gauge reads are index-only scans: measured 144 ms for the old
`GROUP BY state` versus 0.8 ms on 2,000,000 jobs
(docs/results/deploy/d1-queue-gauge-bench-2026-11-25.txt).
Building the index takes a brief write lock on `jobs`; Ledger's jobs table is a local queue.
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX jobs_dead ON jobs (id) WHERE state = 'dead'")


def downgrade() -> None:
    op.execute("DROP INDEX jobs_dead")
