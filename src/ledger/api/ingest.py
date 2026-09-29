"""POST /v1/traces: idempotent, bounded ingest.

OWNER-REWRITE: owner rewrites this against tests/test_ingest.py (vault item 1.4, 🧑).
This is a draft; the tests are the source of truth. Semantics: docs/adr/009.

Idempotency key = (project from the API key, trace_id). The fingerprint is the SHA-256 of the
payload's canonical JSON. INSERT ... ON CONFLICT DO NOTHING makes concurrent duplicates race
safely: exactly one transaction inserts; the others wait on the unique index, then read the
committed row and either replay (same fingerprint) or 409 (different fingerprint).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.types.json import Jsonb

from ledger.api.deps import require_identity
from ledger.auth import Identity
from ledger.identity import turn_id
from ledger.schema import TracePayload

router = APIRouter()


def _turn_row(ident: Identity, payload: TracePayload, t) -> tuple:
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


@router.post("/v1/traces", status_code=201)
def post_trace(
    payload: TracePayload,
    request: Request,
    response: Response,
    ident: Identity = Depends(require_identity),  # noqa: B008 - FastAPI dependency idiom
) -> dict:
    fingerprint = payload.canonical_sha256()
    turns = sorted(payload.turns, key=lambda t: t.turn_index)
    body = {
        "trace_id": payload.trace_id,
        "turn_ids": [turn_id(ident.project_name, payload.trace_id, t.turn_index) for t in turns],
        "turn_count": len(turns),
    }
    with request.app.state.pool.connection() as conn, conn.transaction():
        created = conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, agent, metadata, turn_count) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (project_id, trace_id) DO NOTHING RETURNING 1",
            (
                ident.project_id,
                payload.trace_id,
                fingerprint,
                payload.agent,
                Jsonb(payload.metadata),
                len(turns),
            ),
        ).fetchone()
        if created is None:
            stored = conn.execute(
                "SELECT payload_sha256 FROM traces WHERE project_id = %s AND trace_id = %s",
                (ident.project_id, payload.trace_id),
            ).fetchone()
            if bytes(stored[0]) != fingerprint:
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
                "input, output, retrieved_context, tool_calls, tool_calls_meta, tools_declared, agent_model, "
                "expected_min_steps, metadata) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [_turn_row(ident, payload, t) for t in turns],
            )
    return body
