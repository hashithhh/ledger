"""One partial index over active jobs, so claiming work never walks past finished jobs.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-22

SQL-first. The claim (ledger.queue.CLAIM_SQL) looks for a queued job OR a running job whose lease
expired, oldest first. No single index covered both arms, so Postgres walked the primary key from
job 1 and filtered out every finished job: 219 ms per claim with 1,000,000 finished jobs. The
ingest backlog check had the same gap and scanned the whole table.

`jobs_active` covers both states in id order. The OR in the claim implies its predicate, so the
query itself does not change (ADR-023). It also answers the queued count that jobs_claimable
(0003) served, so that index goes: one index is replaced, not added.
Building it takes a brief write lock on `jobs`.
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX jobs_active ON jobs (id, state) WHERE state IN ('queued', 'running')")
    op.execute("DROP INDEX jobs_claimable")


def downgrade() -> None:
    op.execute("CREATE INDEX jobs_claimable ON jobs (id) WHERE state = 'queued'")
    op.execute("DROP INDEX jobs_active")
