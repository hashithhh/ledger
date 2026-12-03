#!/usr/bin/env python3
"""Export Nexus agent turns as P0 *candidates* (read-only).

Writes every measured Nexus turn to probe/candidates/nexus_turns.jsonl in the
turns.jsonl shape, plus a `_meta` block. It never writes probe/data/: choosing
the ~20 turns for data/turns.jsonl is the owner's job.

Reads (never writes) Nexus's tables, using the mapping in Nexus's models:
  question / answer   <- attribution_runs.query / .answer
  retrieved_context   <- attribution_retrievals.content, ordered by rank
  tool_calls, model   <- chat_messages (server_message_id = attribution_runs.message_id)

If a turn was measured more than once, its earliest attribution run is used:
Stage 1 snapshots the retrieved chunks at answer time, so the earliest run is
closest to what the agent actually saw.

Usage:
  set NEXUS_EXPORT_DSN=postgresql://user:pass@host:5432/dbname
  python probe/export_nexus_turns.py [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

PROBE = Path(__file__).resolve().parent
DEFAULT_OUT = PROBE / "candidates" / "nexus_turns.jsonl"
DSN_ENV = "NEXUS_EXPORT_DSN"

# SELECT only. The connection is also opened read-only, so a write would fail.
QUERY = """
WITH first_run AS (
    SELECT DISTINCT ON (r.message_id)
           r.id, r.message_id, r.query, r.answer, r.status, r.created_at
    FROM attribution_runs AS r
    ORDER BY r.message_id, r.created_at ASC, r.id
)
SELECT fr.id          AS run_id,
       fr.message_id  AS message_id,
       fr.query       AS query,
       fr.answer      AS answer,
       fr.status      AS status,
       fr.created_at  AS created_at,
       m.tool_calls   AS tool_calls,
       m.model_used   AS model_used,
       COALESCE(
           (SELECT json_agg(ar.content ORDER BY ar.rank)
            FROM attribution_retrievals AS ar
            WHERE ar.run_id = fr.id),
           '[]'::json)  AS retrievals
FROM first_run AS fr
LEFT JOIN LATERAL (
    SELECT cm.tool_calls, cm.model_used
    FROM chat_messages AS cm
    WHERE cm.server_message_id = fr.message_id
    ORDER BY cm.created_at ASC
    LIMIT 1
) AS m ON TRUE
ORDER BY fr.created_at ASC, fr.id
"""


class ExportError(Exception):
    pass


def normalise_dsn(dsn: str) -> str:
    """Accept Nexus's SQLAlchemy URL (postgresql+asyncpg://) as a libpq URL."""
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg://", "postgres+asyncpg://"):
        if dsn.startswith(prefix):
            return "postgresql://" + dsn[len(prefix):]
    return dsn


def to_turn(row: dict) -> dict:
    """One exported row -> a turns.jsonl-shaped candidate. No filtering, no edits."""
    retrievals = row["retrievals"] or []
    created = row["created_at"]
    return {
        "id": f"nexus-{row['run_id']}",
        "question": row["query"],
        "retrieved_context": [str(c) for c in retrievals],
        "answer": row["answer"],
        "tool_calls": row["tool_calls"] if row["tool_calls"] is not None else [],
        "source": "synthetic",
        "_meta": {
            "run_id": str(row["run_id"]),
            "message_id": str(row["message_id"]),
            "attribution_status": row["status"],
            "created_at": created.isoformat() if hasattr(created, "isoformat") else created,
            "model_used": row["model_used"],
            "n_retrievals": len(retrievals),
            # null in Nexus means "not recorded", which is not the same as "no tool calls"
            "tool_calls_recorded": row["tool_calls"] is not None,
        },
    }


def check_out_path(out: Path) -> Path:
    out = out.resolve()
    data_dir = (PROBE / "data").resolve()
    if out == data_dir or data_dir in out.parents:
        raise ExportError("refusing to write into probe/data/: pick turns from the candidates file yourself")
    if out.exists():
        raise ExportError(f"{out} already exists; move it aside first (exports are never overwritten)")
    return out


def summarise(turns: list[dict]) -> str:
    models = Counter(t["_meta"]["model_used"] for t in turns)
    status = Counter(t["_meta"]["attribution_status"] for t in turns)
    n_ctx = [t["_meta"]["n_retrievals"] for t in turns]
    no_tools = sum(1 for t in turns if not t["_meta"]["tool_calls_recorded"])
    lines = [f"exported {len(turns)} candidate turns",
             f"  model_used (agent_model evidence): {dict(models)}",
             f"  attribution status: {dict(status)}",
             f"  retrieved chunks per turn: min {min(n_ctx, default=0)}, max {max(n_ctx, default=0)}",
             f"  turns with tool_calls not recorded (null in Nexus): {no_tools}"]
    return "\n".join(lines)


def fetch_rows(dsn: str) -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row

    try:
        with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=10) as conn:
            conn.read_only = True
            return conn.execute(QUERY).fetchall()
    except psycopg.Error as e:  # message only; never echo the DSN
        raise ExportError(f"database error ({type(e).__name__}): {e}") from None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    try:
        dsn = os.environ.get(DSN_ENV)
        if not dsn:
            raise ExportError(f"set {DSN_ENV} to a read-only-capable Postgres URL for the Nexus database")
        out = check_out_path(args.out)
        turns = [to_turn(r) for r in fetch_rows(normalise_dsn(dsn))]
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "x", encoding="utf-8", newline="\n") as f:
            for t in turns:
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
    except ExportError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    print(summarise(turns))
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
