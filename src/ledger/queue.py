"""The Postgres-backed job queue (ADR-007): FOR UPDATE SKIP LOCKED, leases, fencing.

OWNER-REWRITE: owner rewrites claim() (and the lease rules) against tests/test_queue.py
(vault item 2.1, 🧑). This is a draft; the tests are the source of truth.

A claim is a lease. (locked_by, attempts) is the fencing token: complete() and fail() only
succeed for the holder of the current lease, so a worker that lost its lease (crashed, paused,
or timed out and was re-claimed) cannot complete a job twice.
"""

from __future__ import annotations

from dataclasses import dataclass

import psycopg


@dataclass(frozen=True)
class Job:
    id: int
    turn_id: str
    scorer: str
    attempts: int
    worker: str


class LeaseLost(Exception):
    """The job is no longer leased to this worker; its work must be discarded."""


CLAIM_SQL = """
WITH candidate AS (
    SELECT id
      FROM jobs
     WHERE attempts < max_attempts
       AND (   (state = 'queued'  AND visible_at <= now())
            OR (state = 'running' AND locked_at < now() - make_interval(secs => %(vt)s)))
     ORDER BY id
     LIMIT 1
       FOR UPDATE SKIP LOCKED
)
UPDATE jobs AS j
   SET state = 'running', attempts = j.attempts + 1, locked_by = %(worker)s,
       locked_at = now(), updated_at = now()
  FROM candidate
 WHERE j.id = candidate.id
RETURNING j.id, j.turn_id, j.scorer, j.attempts
"""


def claim(conn: psycopg.Connection, worker_id: str, visibility_timeout_s: float) -> Job | None:
    """Lease the oldest claimable job, or return None. Commits immediately."""
    with conn.transaction():
        row = conn.execute(CLAIM_SQL, {"vt": visibility_timeout_s, "worker": worker_id}).fetchone()
    return Job(row[0], row[1], row[2], row[3], worker_id) if row else None


def complete(conn: psycopg.Connection, job: Job) -> None:
    cur = conn.execute(
        "UPDATE jobs SET state = 'done', locked_by = NULL, locked_at = NULL, last_error = NULL, "
        "updated_at = now() WHERE id = %s AND state = 'running' AND locked_by = %s AND attempts = %s",
        (job.id, job.worker, job.attempts),
    )
    if cur.rowcount != 1:
        raise LeaseLost(f"job {job.id} is not leased to {job.worker} (attempt {job.attempts})")


def fail(conn: psycopg.Connection, job: Job, error: str, backoff_s: float) -> str:
    """Release the lease: back to queued after an exponential backoff, or dead at the cap."""
    row = conn.execute(
        "UPDATE jobs SET state = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END, "
        "visible_at = now() + make_interval(secs => %s * power(2, attempts - 1)), "
        "last_error = left(%s, 2000), locked_by = NULL, locked_at = NULL, updated_at = now() "
        "WHERE id = %s AND state = 'running' AND locked_by = %s AND attempts = %s RETURNING state",
        (backoff_s, error, job.id, job.worker, job.attempts),
    ).fetchone()
    if row is None:
        raise LeaseLost(f"job {job.id} is not leased to {job.worker} (attempt {job.attempts})")
    return row[0]


def dead(conn: psycopg.Connection, job: Job, reason: str) -> None:
    """Dead-letter immediately (no retry can help). Lease-fenced like complete/fail."""
    cur = conn.execute(
        "UPDATE jobs SET state = 'dead', last_error = left(%s, 2000), locked_by = NULL, locked_at = NULL, "
        "updated_at = now() WHERE id = %s AND state = 'running' AND locked_by = %s AND attempts = %s",
        (reason, job.id, job.worker, job.attempts),
    )
    if cur.rowcount != 1:
        raise LeaseLost(f"job {job.id} is not leased to {job.worker} (attempt {job.attempts})")


def reap(conn: psycopg.Connection, visibility_timeout_s: float) -> int:
    """Dead-letter jobs whose lease expired on their final attempt (they can never be re-claimed)."""
    cur = conn.execute(
        "UPDATE jobs SET state = 'dead', locked_by = NULL, locked_at = NULL, updated_at = now(), "
        "last_error = coalesce(last_error, '') || ' | lease expired on final attempt' "
        "WHERE state = 'running' AND attempts >= max_attempts "
        "AND locked_at < now() - make_interval(secs => %s)",
        (visibility_timeout_s,),
    )
    return cur.rowcount


def enqueue(
    conn: psycopg.Connection, turn_ids: list[str], scorers: list[str] | tuple[str, ...], max_attempts: int
) -> int:
    """One job per (turn, scorer), in turn order then scorer order. Idempotent. Returns rows inserted."""
    if not turn_ids or not scorers:
        return 0
    cur = conn.execute(
        "INSERT INTO jobs (turn_id, scorer, max_attempts) "
        "SELECT t.turn_id, s.scorer, %s "
        "  FROM unnest(%s::text[]) WITH ORDINALITY AS t (turn_id, tpos) "
        " CROSS JOIN unnest(%s::text[]) WITH ORDINALITY AS s (scorer, spos) "
        " ORDER BY t.tpos, s.spos "
        "ON CONFLICT (turn_id, scorer) DO NOTHING",
        (max_attempts, list(turn_ids), list(scorers)),
    )
    return cur.rowcount


def backlog(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT count(*) FROM jobs WHERE state IN ('queued', 'running')").fetchone()[0]
