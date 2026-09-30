"""GET /v1/audit: the project's audit trail (vault 3.6: who promoted what, when, why). Read-only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ledger.api.deps import require_identity
from ledger.auth import Identity

router = APIRouter()
KEYS = ("id", "actor", "action", "subject", "reason", "details", "created_at")


@router.get("/v1/audit")
def audit(
    request: Request,
    subject: str | None = None,
    after_id: int = 0,
    limit: int = Query(100, ge=1, le=1000),
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    with request.app.state.pool.connection() as conn:
        rows = conn.execute(
            "SELECT id, actor, action, subject, reason, details, created_at FROM audit_log "
            "WHERE project_id = %s AND (%s::text IS NULL OR subject = %s) AND id > %s ORDER BY id LIMIT %s",
            (ident.project_id, subject, subject, after_id, limit),
        ).fetchall()
    items = [dict(zip(KEYS, r, strict=True)) for r in rows]
    for item in items:
        item["created_at"] = item["created_at"].isoformat()
    return {"items": items, "next_after_id": items[-1]["id"] if len(items) == limit else None}
