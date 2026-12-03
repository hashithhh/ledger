"""POST /v1/traces: idempotent, bounded ingest.

OWNER-REWRITE: owner rewrites this against tests/test_ingest.py (vault item 1.4, 🧑).
This is a draft; the tests are the source of truth. Semantics: docs/adr/009 and docs/adr/010.

Idempotency key = (project from the API key, trace_id). The fingerprint is the SHA-256 of the
payload's canonical JSON. INSERT ... ON CONFLICT DO NOTHING makes concurrent duplicates race
safely: exactly one transaction inserts; the others wait on the unique index, then read the
committed row and either replay (same fingerprint) or 409 (different fingerprint).
Jobs are enqueued in the same transaction as the turns (ADR-007: no dual write).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.types.json import Jsonb

from ledger.api.deps import require_identity
from ledger.auth import Identity
from ledger.config import Settings
from ledger.identity import turn_id
from ledger.queue import backlog, enqueue
from ledger.schema import TracePayload, Turn
from ledger.scorers import NEEDS_CONTENT

router = APIRouter()
RETRY_AFTER_S = 5


def _turn_row(ident: Identity, payload: TracePayload, t: Turn) -> tuple:
    content = ident.store_content
    return (
        turn_id(ident.project_name, payload.trace_id, t.turn_index),
        ident.project_id,
        payload.trace_id,
        t.turn_index,
        content,
        t.input if content else None,
        t.output if content else None,
        Jsonb(t.retrieved_context) if content else None,
        Jsonb([c.model_dump(mode="json") for c in t.tool_calls]) if content else None,
        Jsonb(
            [
                {"name": c.name, "error": c.error is not None, "duration_ms": c.duration_ms}
                for c in t.tool_calls
            ]
        ),
        Jsonb([s.model_dump(mode="json") for s in t.tools]),
        t.model,
        t.expected_min_steps,
        Jsonb(t.metadata),
    )


def _fingerprint_of(conn, ident: Identity, trace_id: str) -> bytes | None:
    row = conn.execute(
        "SELECT payload_sha256 FROM traces WHERE project_id = %s AND trace_id = %s",
        (ident.project_id, trace_id),
    ).fetchone()
    return bytes(row[0]) if row else None


def _reject_saturated(conn) -> None:
    conn.execute(
        "INSERT INTO counters (name, value) VALUES ('ingest_rejected_saturated', 1) "
        "ON CONFLICT (name) DO UPDATE SET value = counters.value + 1"
    )
    raise HTTPException(
        429,
        detail={"error": "saturated", "message": "scoring backlog is full; retry later"},
        headers={"Retry-After": str(RETRY_AFTER_S)},
    )


def _insert_or_replay(
    conn,
    ident: Identity,
    payload: TracePayload,
    turns: list[Turn],
    body: dict,
    response: Response,
    s: Settings,
) -> dict:
    fingerprint = payload.canonical_sha256()
    created = conn.execute(
        "INSERT INTO traces (project_id, trace_id, payload_sha256, agent, metadata, turn_count) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (project_id, trace_id) DO NOTHING RETURNING 1",
        (ident.project_id, payload.trace_id, fingerprint, payload.agent, Jsonb(payload.metadata), len(turns)),
    ).fetchone()
    if created is None:
        stored = _fingerprint_of(conn, ident, payload.trace_id)
        if stored != fingerprint and stored == payload.canonical_sha256(legacy_turn_order=True):
            # An exact pre-#55 replay proves the original bytes. Future replays may use any turn order.
            conn.execute(
                "UPDATE traces SET payload_sha256 = %s WHERE project_id = %s AND trace_id = %s "
                "AND payload_sha256 = %s",
                (fingerprint, ident.project_id, payload.trace_id, stored),
            )
        elif stored != fingerprint:
            raise HTTPException(
                409,
                detail={
                    "error": "trace_conflict",
                    "message": "trace_id already exists with a different payload; traces are immutable",
                },
            )
        response.headers["Idempotent-Replay"] = "true"
        return body
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, "
            "input, output, retrieved_context, tool_calls, tool_calls_meta, tools_declared, "
            "agent_model, expected_min_steps, metadata) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [_turn_row(ident, payload, t) for t in turns],
        )
    # Metadata-only projects never get jobs for scorers that need content (vault security boundary).
    scorers = [name for name in s.scorers if ident.store_content or not NEEDS_CONTENT.get(name, False)]
    enqueue(conn, body["turn_ids"], scorers, s.max_attempts)
    return body


@router.post("/v1/traces", status_code=201)
def post_trace(
    payload: TracePayload,
    request: Request,
    response: Response,
    ident: Identity = Depends(require_identity),  # noqa: B008 - FastAPI dependency idiom
) -> dict:
    settings: Settings = request.app.state.settings
    turns = sorted(payload.turns, key=lambda t: t.turn_index)
    body = {
        "trace_id": payload.trace_id,
        "turn_ids": [turn_id(ident.project_name, payload.trace_id, t.turn_index) for t in turns],
        "turn_count": len(turns),
    }
    with request.app.state.pool.connection() as conn:
        # Saturated (docs/adr/010): refuse NEW traces and count the rejection. A replay or conflict of
        # an existing trace writes nothing, so it still gets its normal answer.
        if (
            backlog(conn) >= settings.max_pending_jobs
            and _fingerprint_of(conn, ident, payload.trace_id) is None
        ):
            _reject_saturated(conn)
        with conn.transaction():
            return _insert_or_replay(conn, ident, payload, turns, body, response, settings)
