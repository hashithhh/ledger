"""Promotion API (vault 3.4): review candidate regression cases. Project-scoped by API key.

    GET  /v1/regressions/pending               pending candidates, oldest first, with duplicate counts
                                               and the question, when it is stored
    GET  /v1/regressions?state=...             any state: pending | promoted | discarded | duplicate
    GET  /v1/regressions/{id}                  one case with its snapshot and folded duplicates
    POST /v1/regressions/{id}/promote          {"expected_behaviour", "reason", "input"?}
                                               (ADR-005: expected_behaviour and reason required)
    POST /v1/regressions/{id}/discard          {"reason"}

A decision is made once (409 afterwards), by the calling key's label, and audited in the same
transaction (actor = key label: every case in the suite was approved by someone, ADR-001).

Replay input (ADR-013b option B): a case from a metadata-only project has no stored question, so promoting it
REQUIRES `input`, the question the gate will replay, typed by the reviewer (409 `replay_input_required`
otherwise). A case whose snapshot holds content REJECTS `input` (409 `replay_input_not_allowed`): its replay
input is the stored one. The text is kept on the case only; the audit row records its SHA-256, not the text.
When a promoted case's content is erased (ADR-025), its stored question moves to the same field.
"""

from __future__ import annotations

import hashlib
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ledger.api.deps import read_access, review_access
from ledger.auth import Identity

router = APIRouter()
State = Literal["pending", "promoted", "discarded", "duplicate"]

COLUMNS = (
    "c.id, c.scorer, c.scorer_version, c.state, c.score_value, c.threshold, c.signature, "
    "c.expected_behaviour_draft, c.expected_behaviour, c.duplicate_of, c.decided_by, c.decided_at, "
    "c.decision_reason, c.created_at, t.trace_id, t.turn_index, "
    "(SELECT count(*) FROM cases d WHERE d.duplicate_of = c.id) AS duplicates, "
    "c.replay_input IS NOT NULL AS has_replay_input, c.snapshot->>'input' AS input"
)
KEYS = ("id", "scorer", "scorer_version", "state", "score_value", "threshold", "signature",
        "expected_behaviour_draft", "expected_behaviour", "duplicate_of", "decided_by", "decided_at",
        "decision_reason", "created_at", "trace_id", "turn_index", "duplicates",
        "has_replay_input", "input")  # fmt: skip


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
    ident: Identity = Depends(read_access),  # noqa: B008
) -> dict:
    return _list(request, ident.project_id, "pending", after_id, limit)


@router.get("/v1/regressions")
def list_cases(
    request: Request,
    state: State = "pending",
    after_id: int = 0,
    limit: int = Query(50, ge=1, le=500),
    ident: Identity = Depends(read_access),  # noqa: B008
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
def detail(case_id: int, request: Request, ident: Identity = Depends(read_access)) -> dict:  # noqa: B008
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
    # Only for a metadata-only case (ADR-013b): the question to replay. Kept verbatim (not stripped).
    input: str | None = Field(default=None, min_length=1, max_length=10000)

    @field_validator("expected_behaviour")
    @classmethod
    def _expected(cls, v: str) -> str:
        return _non_blank(v)

    @field_validator("input")
    @classmethod
    def _input(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("must not be blank")
        return v


REPLAY_REQUIRED = (
    "this case comes from a metadata-only project (ADR-013): its question was not stored, so promoting it "
    "requires `input`, the question the gate will replay"
)
REPLAY_NOT_ALLOWED = (
    "this case's snapshot already holds its question; `input` is only for metadata-only cases"
)


def _check_replay_input(conn, project_id: int, case_id: int, replay_input: str | None) -> None:
    """ADR-013b: a metadata-only case needs a reviewer-supplied input; content-stored must not."""
    row = conn.execute(
        "SELECT state, coalesce((snapshot->>'content_stored')::boolean, false) FROM cases "
        "WHERE id = %s AND project_id = %s FOR UPDATE",
        (case_id, project_id),
    ).fetchone()
    if row is None or row[0] != "pending":
        return  # the decide UPDATE below reports 404 / already_decided
    content_stored = row[1]
    if not content_stored and replay_input is None:
        raise HTTPException(409, detail={"error": "replay_input_required", "message": REPLAY_REQUIRED})
    if content_stored and replay_input is not None:
        raise HTTPException(409, detail={"error": "replay_input_not_allowed", "message": REPLAY_NOT_ALLOWED})


def _decide(
    request: Request, ident: Identity, case_id: int, state: str, reason: str, expected: str | None,
    replay_input: str | None = None,
) -> dict:  # fmt: skip
    verb = "promote" if state == "promoted" else "discard"
    with request.app.state.pool.connection() as conn, conn.transaction():
        if state == "promoted":
            _check_replay_input(conn, ident.project_id, case_id, replay_input)
        row = conn.execute(
            "UPDATE cases SET state = %s, expected_behaviour = %s, decided_by = %s, decided_at = now(), "
            "decision_reason = %s, replay_input = %s "
            "WHERE id = %s AND project_id = %s AND state = 'pending' RETURNING id",
            (state, expected, ident.label, reason, replay_input, case_id, ident.project_id),
        ).fetchone()
        if row is None:
            current = conn.execute(
                "SELECT state FROM cases WHERE id = %s AND project_id = %s", (case_id, ident.project_id)
            ).fetchone()
            if current is None:
                raise HTTPException(404, detail="case not found")
            raise HTTPException(409, detail={"error": "already_decided", "state": current[0]})
        details = {"expected_behaviour": expected} if expected is not None else {}
        if replay_input is not None:  # a human supplied it; record the fact and a hash, never the text
            details["replay_input_supplied_by_reviewer"] = True
            details["replay_input_sha256"] = hashlib.sha256(replay_input.encode("utf-8")).hexdigest()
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
    ident: Identity = Depends(review_access),  # noqa: B008
) -> dict:
    return _decide(request, ident, case_id, "promoted", body.reason, body.expected_behaviour, body.input)


@router.post("/v1/regressions/{case_id}/discard")
def discard(
    case_id: int,
    body: DiscardBody,
    request: Request,
    ident: Identity = Depends(review_access),  # noqa: B008
) -> dict:
    return _decide(request, ident, case_id, "discarded", body.reason, None)
