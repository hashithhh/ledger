"""GET /v1/stats: the ingest reject counter, this project's job states and how much content it holds."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ledger.api.deps import read_access
from ledger.auth import Identity
from ledger.retention import policy_text

router = APIRouter()


@router.get("/v1/stats")
def stats(request: Request, ident: Identity = Depends(read_access)) -> dict:  # noqa: B008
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
        cases = dict(
            conn.execute(
                "SELECT state, count(*) FROM cases WHERE project_id = %s GROUP BY state", (ident.project_id,)
            ).fetchall()
        )
        policy = conn.execute(
            "SELECT store_content, content_ttl_s FROM projects WHERE id = %s", (ident.project_id,)
        ).fetchone()
        with_content, awaiting_review = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE EXISTS (SELECT 1 FROM cases c "
            "WHERE c.turn_id = t.turn_id AND c.state = 'pending')) "
            "FROM turns t WHERE t.project_id = %s AND t.content_stored",
            (ident.project_id,),
        ).fetchone()
    return {
        "ingest_rejected_saturated": rejected[0] if rejected else 0,
        "jobs": {s: states.get(s, 0) for s in ("queued", "running", "done", "dead")},
        "project": ident.project_name,
        "key": {"label": ident.label, "role": ident.role},
        "cases": {s: cases.get(s, 0) for s in ("pending", "promoted", "discarded", "duplicate")},
        "content": {
            "policy": policy_text(*policy),
            "turns_with_content": with_content,
            "held_for_review": awaiting_review,  # not erased until a reviewer decides the case
        },
    }
