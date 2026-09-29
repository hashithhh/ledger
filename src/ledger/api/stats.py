"""GET /v1/stats: the ingest reject counter and this project's job states."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ledger.api.deps import require_identity
from ledger.auth import Identity

router = APIRouter()


@router.get("/v1/stats")
def stats(request: Request, ident: Identity = Depends(require_identity)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn:
        rejected = conn.execute(
            "SELECT value FROM counters WHERE name = 'ingest_rejected_saturated'"
        ).fetchone()
        states = dict(
            conn.execute(
                "SELECT j.state, count(*) FROM jobs j JOIN turns t ON t.turn_id = j.turn_id "
                "WHERE t.project_id = %s GROUP BY j.state",
                (ident.project_id,),
            ).fetchall()
        )
    return {
        "ingest_rejected_saturated": rejected[0] if rejected else 0,
        "jobs": {s: states.get(s, 0) for s in ("queued", "running", "done", "dead")},
    }
