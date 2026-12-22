"""Eval-run API (vault 4.1 "run a case"): the CI gate's server side. Project-scoped by API key.

    POST /v1/eval-runs                  {"k"?, "min_passes"?, "label"?, "agent"?} -> frozen promoted suite
    POST /v1/eval-runs/{id}/results     one attempt's agent output for one case (idempotent per attempt)
    GET  /v1/eval-runs                    past runs, newest first
GET  /v1/eval-runs/{id}             attempts, per-case verdicts, run state (decided once, then stored)

The client (ledger run / the GitHub Action) re-invokes the agent-under-test on each case's stored
input; the server stores each attempt as a turn and scores it with the case's own scorer only. Such
turns never propose new cases. Decision rules: ledger.gate.
"""

from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from ledger.api.deps import gate_access, run_access
from ledger.auth import Identity
from ledger.gate import DEFAULT_K, case_verdict, default_min_passes, run_state
from ledger.identity import turn_id
from ledger.queue import enqueue
from ledger.schema import ToolCall, ToolSpec
from ledger.toolcalls import call_metadata

router = APIRouter()
UNRUNNABLE = (
    "no stored input to replay (metadata-only project promoted without a replay input, ADR-013b, "
    "or the content was erased, ADR-025)"
)
SUMMARY_KEY = {"pass": "passed", "fail": "failed", "error": "error", "pending": "pending"}


class CreateRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    k: StrictInt = Field(default=DEFAULT_K, ge=1, le=20)
    min_passes: StrictInt | None = Field(default=None, ge=1)
    label: str | None = Field(default=None, max_length=200)
    agent: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _within_k(self) -> CreateRun:
        if self.min_passes is not None and self.min_passes > self.k:
            raise ValueError("min_passes cannot exceed k")
        return self


class AttemptResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: StrictInt
    attempt: StrictInt = Field(ge=1)
    output: str | None = None
    retrieved_context: list[str] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    model: str | None = Field(default=None, max_length=200)
    expected_min_steps: StrictInt | None = Field(default=None, ge=1)
    agent_error: str | None = Field(default=None, max_length=2000)


RUN_KEYS = (
    "id",
    "k",
    "min_passes",
    "label",
    "agent",
    "created_by",
    "state",
    "summary",
    "created_at",
    "finished_at",
)


def _run_dict(row) -> dict:
    run = dict(zip(RUN_KEYS, row, strict=True))
    for key in ("created_at", "finished_at"):
        run[key] = run[key].isoformat() if run[key] else None
    return run


def _run_row(conn, project_id: int, run_id: int) -> dict:
    row = conn.execute(
        "SELECT id, k, min_passes, label, agent, created_by, state, summary, created_at, finished_at "
        "FROM eval_runs WHERE id = %s AND project_id = %s",
        (run_id, project_id),
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail="eval run not found")
    return _run_dict(row)


def _run_cases(conn, run_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT case_id, scorer, threshold, input, expected_behaviour, scorer_version FROM eval_run_cases "
        "WHERE run_id = %s ORDER BY case_id",
        (run_id,),
    ).fetchall()
    return [
        {
            "case_id": r[0],
            "scorer": r[1],
            "threshold": r[2],
            "input": r[3],
            "expected_behaviour": r[4],
            "scorer_version": r[5],
            "runnable": r[3] is not None,
        }  # fmt: skip
        for r in rows
    ]


@router.post("/v1/eval-runs", status_code=201)
def create_run(body: CreateRun, request: Request, ident: Identity = Depends(gate_access)) -> dict:  # noqa: B008
    min_passes = body.min_passes or default_min_passes(body.k)
    with request.app.state.pool.connection() as conn, conn.transaction():
        run_id = conn.execute(
            "INSERT INTO eval_runs (project_id, k, min_passes, label, agent, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (ident.project_id, body.k, min_passes, body.label, body.agent, ident.label),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO eval_run_cases "
            "(run_id, case_id, scorer, threshold, input, expected_behaviour, scorer_version) "
            # ADR-013b: the stored question, else the reviewer-supplied replay input (metadata-only cases)
            "SELECT %s, id, scorer, threshold, COALESCE(snapshot->>'input', replay_input), "
            "expected_behaviour, scorer_version FROM cases "
            # FOR SHARE: wait for an erase of one of these cases, and leave it out (ADR-025)
            "WHERE project_id = %s AND state = 'promoted' FOR SHARE",
            (run_id, ident.project_id),
        )
        cases = _run_cases(conn, run_id)
        if not cases:  # nothing to regress against
            conn.execute(
                "UPDATE eval_runs SET state = 'passed', finished_at = now(), summary = %s WHERE id = %s",
                (Jsonb({"passed": 0, "failed": 0, "error": 0, "pending": 0}), run_id),
            )
        run = _run_row(conn, ident.project_id, run_id)
    run["cases"] = cases
    return run


def _fingerprint(body: AttemptResult) -> bytes:
    doc = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(doc.encode("utf-8")).digest()


def _store_attempt(
    conn, ident: Identity, run: dict, body: AttemptResult, case_input: str, fingerprint: bytes
) -> str:
    trace = f"evalrun-{run['id']}-case-{body.case_id}-a{body.attempt}"
    tid = turn_id(ident.project_name, trace, 0)
    content = ident.store_content
    metadata = {"ledger_eval_run": run["id"], "case_id": body.case_id, "attempt": body.attempt}
    if body.agent_error:
        metadata["agent_error"] = body.agent_error
    conn.execute(
        "INSERT INTO traces (project_id, trace_id, payload_sha256, agent, metadata, turn_count) "
        "VALUES (%s, %s, %s, %s, %s, 1)",
        (ident.project_id, trace, fingerprint, run["agent"], Jsonb({"ledger_eval_run": run["id"]})),
    )
    calls = [c.model_dump(mode="json") for c in body.tool_calls]
    conn.execute(
        "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, input, output, "
        "retrieved_context, tool_calls, tool_calls_meta, tools_declared, agent_model, expected_min_steps, "
        "metadata) VALUES (%s, %s, %s, 0, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            tid, ident.project_id, trace, content,
            case_input if content else None,
            body.output if content else None,
            Jsonb(body.retrieved_context) if content else None,
            Jsonb(calls) if content else None,
            Jsonb(call_metadata(calls)),
            Jsonb([s.model_dump(mode="json") for s in body.tools]),
            body.model, body.expected_min_steps, Jsonb(metadata),
        ),
    )  # fmt: skip
    conn.execute(
        "INSERT INTO eval_run_attempts (run_id, case_id, attempt, turn_id, agent_error, payload_sha256) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (run["id"], body.case_id, body.attempt, tid, body.agent_error, fingerprint),
    )
    return tid


@router.post("/v1/eval-runs/{run_id}/results", status_code=201)
def post_result(
    run_id: int, body: AttemptResult, request: Request, response: Response,
    ident: Identity = Depends(gate_access),  # noqa: B008
) -> dict:  # fmt: skip
    fingerprint = _fingerprint(body)
    with request.app.state.pool.connection() as conn, conn.transaction():
        run = _run_row(conn, ident.project_id, run_id)
        case = conn.execute(
            # FOR SHARE: an erase of this case waits for this answer, or this request sees it erased (ADR-025)
            "SELECT scorer, input FROM eval_run_cases WHERE run_id = %s AND case_id = %s FOR SHARE",
            (run_id, body.case_id),
        ).fetchone()
        if case is None:
            raise HTTPException(404, detail="case is not part of this eval run")
        if body.attempt > run["k"]:
            raise HTTPException(422, detail=f"attempt must be between 1 and k={run['k']}")
        scorer, case_input = case
        if case_input is None:
            raise HTTPException(409, detail={"error": "case_not_runnable", "message": UNRUNNABLE})
        existing = conn.execute(
            "SELECT turn_id, payload_sha256 FROM eval_run_attempts "
            "WHERE run_id = %s AND case_id = %s AND attempt = %s",
            (run_id, body.case_id, body.attempt),
        ).fetchone()
        if existing is not None:
            if bytes(existing[1]) != fingerprint:
                message = "this attempt was already recorded with other output"
                raise HTTPException(409, detail={"error": "attempt_conflict", "message": message})
            response.headers["Idempotent-Replay"] = "true"
            return {"turn_id": existing[0]}
        if run["state"] != "running":
            raise HTTPException(409, detail={"error": "run_finished", "state": run["state"]})
        tid = _store_attempt(conn, ident, run, body, case_input, fingerprint)
        if not body.agent_error:  # a crashed agent failed the attempt; there is nothing to score
            enqueue(conn, [tid], [scorer], request.app.state.settings.max_attempts)
    return {"turn_id": tid}


ATTEMPTS_SQL = """
SELECT a.case_id, a.attempt, a.agent_error, s.value, s.rationale, s.scorer_version, s.low_confidence, j.state
FROM eval_run_attempts a
JOIN eval_run_cases c ON c.run_id = a.run_id AND c.case_id = a.case_id
LEFT JOIN LATERAL (
    SELECT value, rationale, scorer_version, low_confidence FROM scores
    WHERE turn_id = a.turn_id AND scorer = c.scorer
    ORDER BY (scorer_version = c.scorer_version) DESC, id DESC LIMIT 1
) s ON true
LEFT JOIN jobs j ON j.turn_id = a.turn_id AND j.scorer = c.scorer
WHERE a.run_id = %s
ORDER BY a.case_id, a.attempt
"""


def _outcome(agent_error, value, threshold, job_state) -> tuple[str, str]:
    """(status, gate outcome) of one attempt."""
    if agent_error:
        return "agent_error", "fail"
    if value is not None:
        return "scored", "pass" if value >= threshold else "fail"
    if job_state == "dead":
        return "error", "error"
    return "pending", "pending"


def _evaluate(run: dict, cases: list[dict], rows: list) -> tuple[str, dict]:
    by_case: dict[int, list] = {}
    for case_id, *rest in rows:
        by_case.setdefault(case_id, []).append(rest)
    summary = {"passed": 0, "failed": 0, "error": 0, "pending": 0}
    verdicts = []
    for case in cases:
        attempts, outcomes = [], []
        for attempt, agent_error, value, rationale, version, low, job_state in by_case.get(
            case["case_id"], []
        ):
            status, outcome = _outcome(agent_error, value, case["threshold"], job_state)
            if not agent_error and value is not None and version != case["scorer_version"]:
                status, outcome = "scorer_version_mismatch", "error"
            outcomes.append(outcome)
            attempts.append({"attempt": attempt, "status": status, "value": value,
                             "passed": (value >= case["threshold"]) if status == "scored" else None,
                             "rationale": rationale, "scorer_version": version, "low_confidence": low,
                             "agent_error": agent_error})  # fmt: skip
        if case["runnable"]:
            verdict = case_verdict(outcomes, run["k"], run["min_passes"])
        else:
            verdict = "error"
            case["reason"] = UNRUNNABLE
        case["attempts"], case["verdict"] = attempts, verdict
        verdicts.append(verdict)
        summary[SUMMARY_KEY[verdict]] += 1
    return run_state(verdicts), summary


@router.get("/v1/eval-runs")
def list_runs(
    request: Request,
    before_id: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=200),
    ident: Identity = Depends(run_access),  # noqa: B008
) -> dict:
    """Past runs, newest first. A run whose result nobody has read yet still says `running`."""
    with request.app.state.pool.connection() as conn:
        rows = conn.execute(
            "SELECT id, k, min_passes, label, agent, created_by, state, summary, created_at, finished_at "
            "FROM eval_runs WHERE project_id = %s AND id < coalesce(%s, 9223372036854775807) "
            "ORDER BY id DESC LIMIT %s",
            (ident.project_id, before_id, limit),
        ).fetchall()
    items = [_run_dict(r) for r in rows]
    return {"items": items, "next_before_id": items[-1]["id"] if len(items) == limit else None}


@router.get("/v1/eval-runs/{run_id}")
def get_run(run_id: int, request: Request, ident: Identity = Depends(run_access)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn:
        run = _run_row(conn, ident.project_id, run_id)
        cases = _run_cases(conn, run_id)
        state, summary = _evaluate(run, cases, conn.execute(ATTEMPTS_SQL, (run_id,)).fetchall())
        if run["state"] == "running" and state != "running":
            with conn.transaction():  # decided once; the stored state is what later reads return
                conn.execute(
                    "UPDATE eval_runs SET state = %s, summary = %s, finished_at = now() "
                    "WHERE id = %s AND state = 'running'",
                    (state, Jsonb(summary), run_id),
                )
            run = _run_row(conn, ident.project_id, run_id)
    if run["state"] != "running":
        state = run["state"]
    run.update(state=state, summary=summary, cases=cases)
    run["failing_cases"] = [c["case_id"] for c in cases if c["verdict"] == "fail"]
    return run
