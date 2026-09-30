"""Nexus adapter: Nexus attribution manifests -> Ledger traces. Reads Nexus READ-ONLY; changes nothing.

Source of truth for the shapes: Nexus `apps/api/alembic/versions/0007_attribution.py` and
`0008_attribution_claims.py` (Nexus commit b5ee7f2). One Nexus turn (an `attribution_runs.message_id`)
becomes one Ledger trace `nexus-<message_id>` with one turn:

- input = `query`, output = `answer`
- retrieved_context = `attribution_retrievals.content` in `rank` order (documents and memories);
  the sources are kept in metadata
- model / agent = `run_metadata.model_used` / `run_metadata.agent_name`
- claim counts (Nexus's own support measurement) are kept as metadata, never as a Ledger score
- a re-measured message uses its newest `completed` run, else its newest non-failed run; messages
  with only failed runs are skipped
- `user_id` is never read

Gap (logged, not worked around): Nexus manifests carry **no tool calls and no sub-agent path**, so
Nexus turns reach Ledger with `tool_calls = []`. Recording them would need a change inside Nexus,
which is out of bounds ("Nexus is closed, not reopened"). Tool-call correctness therefore cannot be
measured on Nexus traces, and path efficiency is low-confidence there.

    python -m ledger.adapters.nexus --nexus-dsn postgresql://... --ledger-url http://127.0.0.1:8080 \\
        --api-key-env LEDGER_API_KEY --dataset nexus-scripted-workload [--since 2026-09-01] [--limit 1000]
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any

ADAPTER_VERSION = "nexus-attribution/v1"

FETCH_SQL = """
WITH ranked AS (
    SELECT r.id, r.message_id, r.query, r.answer, r.route, r.status, r.run_metadata, r.created_at,
           row_number() OVER (
               PARTITION BY r.message_id ORDER BY (r.status = 'completed') DESC, r.created_at DESC, r.id
           ) AS rn
    FROM attribution_runs r
    WHERE r.status <> 'failed'
)
SELECT k.id::text, k.message_id::text, k.query, k.answer, k.route, k.status, k.run_metadata,
       coalesce((SELECT json_agg(json_build_object('source', t.source, 'content', t.content) ORDER BY t.rank)
                 FROM attribution_retrievals t WHERE t.run_id = k.id), '[]'::json),
       (SELECT count(*) FROM attribution_claims c WHERE c.run_id = k.id),
       (SELECT count(*) FROM attribution_claims c WHERE c.run_id = k.id AND NOT c.supported)
FROM ranked k
WHERE k.rn = 1 AND (%(since)s::timestamptz IS NULL OR k.created_at > %(since)s::timestamptz)
ORDER BY k.created_at, k.message_id
LIMIT %(limit)s
"""


def fetch_manifests(conn, since: str | None = None, limit: int = 1000) -> list[dict]:
    """Read manifests in a READ ONLY transaction (the connection is switched to read-only first)."""
    conn.read_only = True
    rows = conn.execute(FETCH_SQL, {"since": since, "limit": limit}).fetchall()
    keys = ("run_id", "message_id", "query", "answer", "route", "status", "run_metadata", "retrievals",
            "claim_count", "unsupported_claim_count")  # fmt: skip
    return [dict(zip(keys, row, strict=True)) for row in rows]


def manifest_to_trace(manifest: dict, dataset: str) -> dict:
    if not dataset or not dataset.strip():
        raise ValueError(
            "a dataset label is required (e.g. 'nexus-scripted-workload'); every table says its source"
        )
    meta = manifest.get("run_metadata") or {}
    retrievals = manifest.get("retrievals") or []
    turn_meta: dict[str, Any] = {
        "nexus_run_id": manifest.get("run_id"),
        "nexus_status": manifest.get("status"),
        "route": manifest.get("route"),
        "retrieval_sources": [r.get("source") for r in retrievals],
        "claim_count": manifest.get("claim_count"),
        "unsupported_claim_count": manifest.get("unsupported_claim_count"),
        "tool_calls_available": False,
    }
    return {
        "trace_id": f"nexus-{manifest['message_id']}",
        "agent": meta.get("agent_name") or "nexus",
        "metadata": {"source": "nexus", "dataset": dataset.strip(), "adapter": ADAPTER_VERSION},
        "turns": [
            {
                "turn_index": 0,
                "input": manifest.get("query"),
                "output": manifest.get("answer"),
                "retrieved_context": [str(r.get("content", "")) for r in retrievals],
                "tool_calls": [],
                "model": meta.get("model_used"),
                "metadata": {k: v for k, v in turn_meta.items() if v is not None},
            }
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ledger.adapters.nexus", description="Import Nexus manifests", allow_abbrev=False
    )
    parser.add_argument("--nexus-dsn", required=True, help="Nexus Postgres DSN; opened read-only")
    parser.add_argument("--ledger-url", required=True)
    parser.add_argument("--api-key-env", required=True, help="NAME of the env var holding the Ledger key")
    parser.add_argument(
        "--dataset", required=True, help="label stored on every trace, e.g. nexus-scripted-workload"
    )
    parser.add_argument("--since", default=None)
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args(argv)
    key = os.environ.get(args.api_key_env, "")
    if not key:
        print("error: the env var named by --api-key-env is empty", file=sys.stderr)
        return 2

    import psycopg

    from ledger.client import LedgerClient, LedgerError

    with psycopg.connect(args.nexus_dsn, connect_timeout=5) as conn:
        manifests = fetch_manifests(conn, args.since, args.limit)
        conn.rollback()  # nothing to commit: read-only
    new = replayed = failed = 0
    with LedgerClient(args.ledger_url, key) as client:
        for manifest in manifests:
            try:
                _, was_replay = client.ingest(manifest_to_trace(manifest, args.dataset))
            except LedgerError as exc:
                failed += 1
                print(f"failed nexus-{manifest['message_id']}: {exc}", file=sys.stderr)
                continue
            replayed += was_replay
            new += not was_replay
    print(f"imported {len(manifests)} traces ({new} new, {replayed} replayed, {failed} failed)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
