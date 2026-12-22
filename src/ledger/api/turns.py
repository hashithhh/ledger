"""GET /v1/turns/{turn_id}: a turn with its scores (value, rationale, low_confidence) and jobs.
Project-scoped: a turn from another project is indistinguishable from a missing one (404)."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request

from ledger.api.deps import read_access
from ledger.auth import Identity

router = APIRouter()
TURN_ID_RE = re.compile(r"^[0-9a-f]{64}$")


@router.get("/v1/turns/{turn_id}")
def get_turn(turn_id: str, request: Request, ident: Identity = Depends(read_access)) -> dict:  # noqa: B008
    if not TURN_ID_RE.match(turn_id):
        raise HTTPException(404, detail="turn not found")
    with request.app.state.pool.connection() as conn:
        row = conn.execute(
            "SELECT turn_id, trace_id, turn_index, content_stored, input, output, retrieved_context, "
            "tool_calls, tool_calls_meta, agent_model, created_at, content_erased_at "
            "FROM turns WHERE turn_id = %s AND project_id = %s",
            (turn_id, ident.project_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, detail="turn not found")
        scores = conn.execute(
            "SELECT scorer, scorer_version, value, rationale, low_confidence, details, created_at "
            "FROM scores WHERE turn_id = %s ORDER BY scorer, created_at",
            (turn_id,),
        ).fetchall()
        jobs = conn.execute(
            "SELECT scorer, state, attempts, last_error FROM jobs WHERE turn_id = %s ORDER BY id", (turn_id,)
        ).fetchall()
    keys = ("turn_id", "trace_id", "turn_index", "content_stored", "input", "output", "retrieved_context",
            "tool_calls", "tool_calls_meta", "agent_model", "created_at", "content_erased_at")  # fmt: skip
    turn = dict(zip(keys, row, strict=True))
    for key in ("created_at", "content_erased_at"):
        turn[key] = turn[key].isoformat() if turn[key] else None
    turn["scores"] = [
        {
            "scorer": s[0],
            "scorer_version": s[1],
            "value": s[2],
            "rationale": s[3],
            "low_confidence": s[4],
            "details": s[5],
            "created_at": s[6].isoformat(),
        }
        for s in scores
    ]
    turn["jobs"] = [{"scorer": j[0], "state": j[1], "attempts": j[2], "last_error": j[3]} for j in jobs]
    return turn
