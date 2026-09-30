"""Promotion API (vault 3.4): review candidate regression cases. Project-scoped by API key.

    GET  /v1/regressions/pending               pending candidates, oldest first, with duplicate counts
    GET  /v1/regressions?state=...             any state: pending | promoted | discarded | duplicate
    GET  /v1/regressions/{id}                  one case with its snapshot and folded duplicates
    POST /v1/regressions/{id}/promote          {"expected_behaviour", "reason"}   (ADR-005: both required)
    POST /v1/regressions/{id}/discard          {"reason"}

A decision is made once (409 afterwards), by the calling key's label, and audited in the same
transaction (actor = key label: every case in the suite was approved by someone, ADR-001).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ledger.api.deps import require_identity
from ledger.auth import Identity

router = APIRouter()
State = Literal["pending", "promoted", "discarded", "duplicate"]

COLUMNS = (
    "c.id, c.scorer, c.scorer_version, c.state, c.score_value, c.threshold, c.signature, "
    "c.expected_behaviour_draft, c.expected_behaviour, c.duplicate_of, c.decided_by, c.decided_at, "
    "c.decision_reason, c.created_at, t.trace_id, t.turn_index, "
    "(SELECT count(*) FROM cases d WHERE d.duplicate_of = c.id) AS duplicates"
)
KEYS = ("id", "scorer", "scorer_version", "state", "score_value", "threshold", "signature",
        "expected_behaviour_draft", "expected_behaviour", "duplicate_of", "decided_by", "decided_at",
        "decision_reason", "created_at", "trace_id", "turn_index", "duplicates")  # fmt: skip


def _item(row) -> dict:
    item = dict(zip(KEYS, row, strict=True))
    for key in ("decided_at", "created_at"):
        if item[key] is not None:
            item[key] = item[key].isoformat()
    return item


def _list(request: Request, project_id: int, state: str, after_id: int, limit: int) -> dict:
    with request.app.state.pool.connection() as conn:
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM cases c JOIN turns t ON t.turn_id = c.turn_id "  # noqa: S608 - constant
            "WHERE c.project_id = %s AND c.state = %s AND c.id > %s ORDER BY c.id LIMIT %s",
            (project_id, state, after_id, limit),
        ).fetchall()
    items = [_item(r) for r in rows]
    return {"items": items, "next_after_id": items[-1]["id"] if len(items) == limit else None}


@router.get("/v1/regressions/pending")
def pending(
    request: Request,
    after_id: int = 0,
    limit: int = Query(50, ge=1, le=500),
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    return _list(request, ident.project_id, "pending", after_id, limit)


@router.get("/v1/regressions")
def list_cases(
    request: Request,
    state: State = "pending",
    after_id: int = 0,
    limit: int = Query(50, ge=1, le=500),
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    return _list(request, ident.project_id, state, after_id, limit)


def _detail(conn, project_id: int, case_id: int) -> dict:
    row = conn.execute(
        f"SELECT {COLUMNS}, c.snapshot FROM cases c JOIN turns t ON t.turn_id = c.turn_id "  # noqa: S608
        "WHERE c.id = %s AND c.project_id = %s",
        (case_id, project_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail="case not found")
    item = _item(row[:-1])
    item["snapshot"] = row[-1]
    dups = conn.execute("SELECT id FROM cases WHERE duplicate_of = %s ORDER BY id", (case_id,)).fetchall()
    item["duplicate_ids"] = [r[0] for r in dups]
    return item


@router.get("/v1/regressions/{case_id}")
def detail(case_id: int, request: Request, ident: Identity = Depends(require_identity)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn:
        return _detail(conn, ident.project_id, case_id)


def _non_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value.strip()


class DiscardBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str) -> str:
        return _non_blank(v)


class PromoteBody(DiscardBody):
    expected_behaviour: str = Field(min_length=1, max_length=4000)

    @field_validator("expected_behaviour")
    @classmethod
    def _expected(cls, v: str) -> str:
        return _non_blank(v)


def _decide(
    request: Request, ident: Identity, case_id: int, state: str, reason: str, expected: str | None
) -> dict:
    verb = "promote" if state == "promoted" else "discard"
    with request.app.state.pool.connection() as conn, conn.transaction():
        row = conn.execute(
            "UPDATE cases SET state = %s, expected_behaviour = %s, decided_by = %s, decided_at = now(), "
            "decision_reason = %s WHERE id = %s AND project_id = %s AND state = 'pending' RETURNING id",
            (state, expected, ident.label, reason, case_id, ident.project_id),
        ).fetchone()
        if row is None:
            current = conn.execute(
                "SELECT state FROM cases WHERE id = %s AND project_id = %s", (case_id, ident.project_id)
            ).fetchone()
            if current is None:
                raise HTTPException(404, detail="case not found")
            raise HTTPException(409, detail={"error": "already_decided", "state": current[0]})
        details = {"expected_behaviour": expected} if expected is not None else {}
        conn.execute(
            "INSERT INTO audit_log (project_id, actor, actor_key_id, action, subject, reason, details) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                ident.project_id,
                ident.label,
                ident.key_id,
                f"case.{verb}",
                f"case:{case_id}",
                reason,
                Jsonb(details),
            ),
        )
        return _detail(conn, ident.project_id, case_id)


@router.post("/v1/regressions/{case_id}/promote")
def promote(
    case_id: int,
    body: PromoteBody,
    request: Request,
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    return _decide(request, ident, case_id, "promoted", body.reason, body.expected_behaviour)


@router.post("/v1/regressions/{case_id}/discard")
def discard(
    case_id: int,
    body: DiscardBody,
    request: Request,
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    return _decide(request, ident, case_id, "discarded", body.reason, None)
