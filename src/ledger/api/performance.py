"""Performance import/review/frozen-run API, separate from the quality queue.

Complete owner evidence is evaluated atomically. There is no attempt endpoint
which can publish an early majority, no judge, and no inference launcher. Live
re-invocation and L8/L9/L10 qualification belong to the owner-run Gate 4 scripts.
"""

from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from ledger.api.deps import require_identity
from ledger.auth import Identity
from ledger.perf_contract import PerfContract
from ledger.perf_evidence import (
    analyze_document,
    baseline_provenance_issues,
    canonical_json,
    document_sha256,
    infrastructure_decision,
)
from ledger.perf_gate import ATTEMPTS, MIN_PASSES
from ledger.perf_labels import refuse_rehearsal
from ledger.scorers.base import NotScorable, TurnView
from ledger.scorers.performance import DecodeThroughputScorer, FirstChunkScorer, PromptEvalScorer

router = APIRouter(prefix="/v1/perf", tags=["performance"])
SCORER_VERSIONS = {s.name: s.version for s in (DecodeThroughputScorer, FirstChunkScorer, PromptEvalScorer)}
SIGNALS = ("residency_changed", "vram_envelope_exceeded")


class StoredHashMismatch(Exception):
    """Stored performance content no longer matches a hash recorded with it."""


def install(app: FastAPI) -> None:
    app.include_router(router)

    @app.exception_handler(StoredHashMismatch)
    async def stored_hash_mismatch(request: Request, exc: StoredHashMismatch):
        # Never served or reclassified: the row changed outside the append-only API.
        return JSONResponse({"detail": str(exc)}, status_code=500)

    @app.exception_handler(psycopg.errors.CheckViolation)
    async def project_isolation_error(request: Request, exc: psycopg.errors.CheckViolation):
        if exc.diag.constraint_name == "perf_project_isolation":
            return JSONResponse({"detail": exc.diag.message_primary}, status_code=409)
        # No other constraint failure is reclassified as an expected conflict.
        return JSONResponse({"detail": "database constraint failure"}, status_code=500)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def storable(self):
        canonical_json(self.model_dump())
        return self


class Artifact(Body):
    uri: str = Field(min_length=1, max_length=4000)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("uri")
    @classmethod
    def nonblank_uri(cls, value):
        if not value.strip():
            raise ValueError("artifact URI must not be blank")
        return value


class RecordBody(Body):
    contract_snapshot: dict
    evidence: dict
    artifacts: list[Artifact] = Field(min_length=1)
    source: Literal["owner", "correctness"] = "owner"
    propose: StrictBool = False
    run_id: StrictInt | None = Field(default=None, gt=0)
    request_records: list[dict] = Field(default_factory=list)
    # Checked and hashed as sent, like contract_snapshot and evidence (perf_evidence).
    baseline_provenance: dict | None = None

    @model_validator(mode="before")
    @classmethod
    def no_rehearsal_artifacts(cls, value):
        refuse_rehearsal(value)
        return value

    @field_validator("contract_snapshot")
    @classmethod
    def refuse_fixed_fake_pins(cls, snapshot):
        # Fixed Gate 4 fake-server identities; independent of artifact/source labels.
        contract = snapshot.get("contract")
        if isinstance(contract, dict) and (
            contract.get("ollama_version") == "FAKE-DRY-RUN"
            or contract.get("model_digest") == sha256(b"FAKE-DRY-RUN model").hexdigest()
        ):
            raise ValueError("fixed fake-server pins are not accepted as performance evidence")
        return snapshot

    @model_validator(mode="after")
    def replay_does_not_propose(self):
        if self.run_id is not None and self.propose:
            raise ValueError("a frozen run cannot propose or rebaseline a case")
        if self.propose and self.baseline_provenance is None:
            raise ValueError("propose=true requires baseline_provenance for B")
        if not self.propose and self.baseline_provenance is not None:
            raise ValueError("baseline_provenance is only accepted with propose=true")
        return self


class DecisionBody(Body):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()


class PromoteBody(DecisionBody):
    expected_behaviour: str = Field(min_length=1, max_length=4000)

    @field_validator("expected_behaviour")
    @classmethod
    def expected_nonblank(cls, value):
        return cls.nonblank(value)


class RunBody(Body):
    case_id: StrictInt | None = Field(default=None, gt=0)
    k: StrictInt = ATTEMPTS
    min_passes: StrictInt = MIN_PASSES

    @model_validator(mode="after")
    def registered_policy(self):
        if self.k != ATTEMPTS or self.min_passes != MIN_PASSES:
            raise ValueError("registered performance policy is k=3/min_passes=2")
        return self


DETAIL_SQL = {
    "record": "SELECT to_jsonb(t) FROM perf_records t WHERE project_id = %s AND id = %s",
    "case": "SELECT to_jsonb(t) FROM perf_cases t WHERE project_id = %s AND id = %s",
    "run": "SELECT to_jsonb(t) FROM perf_runs t WHERE project_id = %s AND id = %s",
}


def _sha(value) -> str | None:
    try:
        return document_sha256(value)
    except ValueError:
        return None


def _contract_sha(snapshot) -> str | None:
    try:
        return PerfContract.from_snapshot(snapshot).sha256  # Recomputes and checks the embedded digest.
    except (ValueError, TypeError, AttributeError):
        return None


def _verify(kind: str, item_id: int, checks) -> None:
    failed = [name for name, ok in checks if not ok]
    if failed:
        raise StoredHashMismatch(
            f"stored performance {kind} #{item_id} failed hash verification: {', '.join(failed)}"
        )


def _verify_record(conn, project_id: int, item: dict) -> None:
    payload, analysis = item["payload"], item["analysis"]
    _verify(
        "record",
        item["id"],
        (
            ("evidence_sha256", _sha(payload.get("evidence")) == item["evidence_sha256"]),
            ("payload_sha256", _sha(payload) == item["payload_sha256"]),
            ("analysis_sha256", _sha(analysis) == item["analysis_sha256"]),
            (
                "contract_sha256",
                _contract_sha(analysis.get("evaluated_contract_snapshot")) == item["contract_sha256"],
            ),
            ("run_id", payload.get("run_id") == item["run_id"]),
            ("source", payload.get("source") == item["source"]),
        ),
    )


def _verify_case(conn, project_id: int, item: dict) -> None:
    snapshot = item["snapshot"]
    contract_sha = _contract_sha(snapshot.get("contract_snapshot"))
    provenance = snapshot.get("baseline_provenance")
    provenance_ok = (
        contract_sha is not None
        and snapshot.get("baseline_provenance_sha256") == _sha(provenance)
        and not baseline_provenance_issues(
            provenance, PerfContract.from_snapshot(snapshot["contract_snapshot"])
        )
    )
    source = _row(conn, "record", project_id, item["source_record_id"])
    _verify(
        "case",
        item["id"],
        (
            ("snapshot_sha256", _sha(snapshot) == item["snapshot_sha256"]),
            (
                "contract_sha256",
                contract_sha is not None
                and contract_sha == item["contract_sha256"] == snapshot.get("contract_sha256"),
            ),
            ("source_record_id", snapshot.get("source_record_id") == item["source_record_id"]),
            ("evidence_sha256", snapshot.get("evidence_sha256") == source["evidence_sha256"]),
            ("baseline_provenance", provenance_ok),
        ),
    )


def _verify_run(conn, project_id: int, item: dict) -> None:
    snapshot = item["snapshot"]
    checks = [("snapshot_sha256", _sha(snapshot) == item["snapshot_sha256"])]
    if item["case_id"] is not None:
        case = _row(conn, "case", project_id, item["case_id"])
        checks += [
            (
                "case_snapshot_sha256",
                snapshot.get("case_id") == item["case_id"]
                and snapshot.get("case_snapshot_sha256") == case["snapshot_sha256"],
            ),
            ("contract_sha256", _contract_sha(snapshot.get("contract_snapshot")) == case["contract_sha256"]),
        ]
    if item["record_id"] is not None:
        decided = _row(conn, "record", project_id, item["record_id"])
        result, signals = item["result"] or {}, decided["analysis"].get("reason_signals") or {}
        checks += [
            ("record_id", decided["run_id"] == item["id"]),
            (
                "result",
                decided["analysis"].get("decision") == result
                and (item["state"], item["exit_code"]) == (result.get("state"), result.get("exit_code")),
            ),
            (
                "reason_signals",
                all(item[name] == (signals.get(name) or {}).get("present") for name in SIGNALS),
            ),
        ]
    _verify("run", item["id"], checks)


VERIFY = {"record": _verify_record, "case": _verify_case, "run": _verify_run}


def _row(conn, kind: str, project_id: int, item_id: int) -> dict:
    """A stored row whose hashes were recomputed now; a mismatch is never returned."""
    row = conn.execute(DETAIL_SQL[kind], (project_id, item_id)).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"performance {kind} not found")
    VERIFY[kind](conn, project_id, row[0])
    return row[0]


def _detail(conn, kind: str, project_id: int, item_id: int) -> dict:
    item = _row(conn, kind, project_id, item_id)
    if kind == "record":
        item.update(item.pop("payload"))
        item.update(item.pop("analysis"))
        candidate = conn.execute(
            "SELECT id FROM perf_cases WHERE project_id = %s AND source_record_id = %s", (project_id, item_id)
        ).fetchone()
        item["case_id"] = candidate[0] if candidate else None
    return item


def _enroll(conn, ident: Identity) -> None:
    # A single project lock also serializes idempotent imports and case creation.
    conn.execute("SELECT id FROM projects WHERE id = %s FOR UPDATE", (ident.project_id,)).fetchone()
    if not ident.store_content:
        raise HTTPException(409, detail="performance raw evidence requires a content-storing project")
    conn.execute(
        "INSERT INTO perf_projects (project_id) VALUES (%s) ON CONFLICT DO NOTHING", (ident.project_id,)
    )


def _audit(conn, ident: Identity, action: str, subject: str, reason: str, details: dict) -> None:
    conn.execute(
        "INSERT INTO audit_log (project_id, actor, actor_key_id, action, subject, reason, details) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (ident.project_id, ident.label, ident.key_id, f"perf.{action}", subject, reason, Jsonb(details)),
    )


def _scorers(
    snapshot: dict, evidence: dict, request_records: list, prior: int, minimum: int, project_id: int
):
    def view(records):
        return TurnView(
            "performance-import",
            project_id,
            False,
            None,
            None,
            None,
            None,
            [],
            [],
            None,
            None,
            {
                "performance": {
                    "contract_snapshot": snapshot,
                    "records": records,
                    "phase": "steady",
                    "prior_samples": prior,
                    "request_records": request_records,
                }
            },
        )

    attempts = []
    rows = evidence.get("attempts", [])
    for records in rows if isinstance(rows, list | tuple) else []:
        try:
            score = asdict(DecodeThroughputScorer(minimum).score(view(records)))
        except NotScorable as exc:
            score = {"value": None, "rationale": str(exc), "low_confidence": True, "unscorable": True}
        attempts.append(score)
    secondary = {s.name: asdict(s(minimum).score(view([]))) for s in (FirstChunkScorer, PromptEvalScorer)}
    return {"versions": SCORER_VERSIONS, "attempts": attempts, "secondary": secondary}


def _check_proposal(conn, project_id: int, body: RecordBody) -> None:
    """Refuse loudly, before anything is stored, rather than create no case silently."""
    try:
        contract = PerfContract.from_snapshot(body.contract_snapshot)
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(422, detail="a proposal needs a valid, hash-bound contract snapshot") from exc
    issues = baseline_provenance_issues(body.baseline_provenance, contract)
    if issues:
        raise HTTPException(422, detail={"baseline_provenance": issues})
    active = conn.execute(
        "SELECT id, state FROM perf_cases WHERE project_id = %s AND contract_sha256 = %s "
        "AND state IN ('pending', 'promoted')",
        (project_id, contract.sha256),
    ).fetchone()
    if active:
        raise HTTPException(
            409,
            detail=f"performance case #{active[0]} is already {active[1]} for contract {contract.sha256}; "
            "a new proposal needs that case discarded or a new contract",
        )


@router.post("/records", status_code=201)
def import_record(
    body: RecordBody,
    request: Request,
    response: Response,
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    payload = body.model_dump()
    evidence_hash, payload_hash = document_sha256(body.evidence), document_sha256(payload)
    with request.app.state.pool.connection() as conn, conn.transaction():
        _enroll(conn, ident)
        existing = conn.execute(
            "SELECT id, payload_sha256 FROM perf_records WHERE project_id = %s AND evidence_sha256 = %s",
            (ident.project_id, evidence_hash),
        ).fetchone()
        if existing:
            if existing[1] != payload_hash:
                raise HTTPException(409, detail="evidence already recorded with a different payload/run")
            response.headers["Idempotent-Replay"] = "true"
            return _detail(conn, "record", ident.project_id, existing[0])
        if body.propose:
            _check_proposal(conn, ident.project_id, body)

        frozen = None
        snapshot = body.contract_snapshot
        if body.run_id is not None:
            conn.execute(
                "SELECT id FROM perf_runs WHERE project_id = %s AND id = %s FOR UPDATE",
                (ident.project_id, body.run_id),
            ).fetchone()
            frozen = _detail(conn, "run", ident.project_id, body.run_id)
            if frozen["state"] != "running":
                raise HTTPException(409, detail="performance run is already decided")
            snapshot = frozen["snapshot"]["contract_snapshot"]
        decision, compared, guards, signals = analyze_document(snapshot, body.evidence)
        extra = []
        if frozen and snapshot != body.contract_snapshot:
            extra.append("contract_mismatch")
        if frozen and frozen["snapshot"]["scorer_versions"] != SCORER_VERSIONS:
            extra.append("scorer_version_mismatch")
        if extra:
            decision.update(
                exit_code=2, state="error", reasons=list(dict.fromkeys([*extra, *decision["reasons"]]))
            )
        try:
            contract_hash = PerfContract.from_snapshot(snapshot).sha256
        except (ValueError, TypeError, AttributeError):
            contract_hash = None
        prior = conn.execute(
            "SELECT coalesce(sum(jsonb_array_length(analysis->'scorers'->'attempts')), 0) "
            "FROM perf_records WHERE project_id = %s AND contract_sha256 = %s "
            "AND (analysis->'decision'->>'exit_code')::int <> 2",
            (ident.project_id, contract_hash),
        ).fetchone()[0]
        scores = _scorers(
            snapshot,
            body.evidence,
            body.request_records,
            prior,
            request.app.state.settings.cold_start_min_samples,
            ident.project_id,
        )
        analysis = {
            "decision": decision,
            "comparisons": compared,
            "guard_results": guards,
            "reason_signals": signals,
            "scorers": scores,
            "evaluated_contract_snapshot": snapshot,
        }
        rid = conn.execute(
            "INSERT INTO perf_records (project_id, run_id, evidence_sha256, payload_sha256, contract_sha256, "
            "analysis_sha256, payload, analysis, source, created_by) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (
                ident.project_id,
                body.run_id,
                evidence_hash,
                payload_hash,
                contract_hash,
                document_sha256(analysis),
                Jsonb(payload),
                Jsonb(analysis),
                body.source,
                ident.label,
            ),
        ).fetchone()[0]
        provenance = {
            "contract_sha256": contract_hash,
            "evidence_sha256": evidence_hash,
            "artifacts": payload["artifacts"],
            "source": body.source,
        }
        _audit(conn, ident, "record", f"perf_record:{rid}", "complete evidence import", provenance)
        if decision["exit_code"] == 2:
            _audit(
                conn,
                ident,
                "condition_invalid",
                f"perf_record:{rid}",
                ", ".join(decision["reasons"]),
                {**provenance, "signals": decision["signals"]},
            )
        candidate = None
        # Exit 2 evidence is retained but is never a candidate (ADR-022: "A low rate
        # without valid conditions is not a performance failure candidate").
        if body.propose and decision["exit_code"] != 2:
            baseline = {
                "baseline_provenance": body.baseline_provenance,
                "baseline_provenance_sha256": document_sha256(body.baseline_provenance),
            }
            candidate_snapshot = {
                "contract_snapshot": snapshot,
                "scorer_versions": SCORER_VERSIONS,
                "source_record_id": rid,
                **provenance,
                **baseline,
                "decision": decision,
                "guard_results": guards,
                "metric": "decode_tokens_per_second",
                "direction": "higher_is_better",
                "allowance": "R_a >= 0.95 * B; at least 2 of 3 attempts",
            }
            # _check_proposal ran under the project lock, so no active case can exist here.
            candidate = conn.execute(
                "INSERT INTO perf_cases (project_id, source_record_id, contract_sha256, snapshot, "
                "snapshot_sha256, expected_behaviour_draft) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                (
                    ident.project_id,
                    rid,
                    contract_hash,
                    Jsonb(candidate_snapshot),
                    document_sha256(candidate_snapshot),
                    "Review the bound workload, L8 provenance, expected Ollama residency and "
                    "memory interval; retain at least 95% of B in at least two of three attempts.",
                ),
            ).fetchone()[0]
            _audit(
                conn,
                ident,
                "propose",
                f"perf_case:{candidate}",
                "explicit candidate request",
                {**provenance, "baseline_provenance_sha256": baseline["baseline_provenance_sha256"]},
            )
        if frozen:
            conn.execute(
                "UPDATE perf_runs SET state=%s, exit_code=%s, result=%s, record_id=%s, residency_changed=%s, "
                "vram_envelope_exceeded=%s, finished_at=now() WHERE project_id=%s AND id=%s",
                (
                    decision["state"],
                    decision["exit_code"],
                    Jsonb(decision),
                    rid,
                    signals["residency_changed"]["present"],
                    signals["vram_envelope_exceeded"]["present"],
                    ident.project_id,
                    body.run_id,
                ),
            )
        _audit(
            conn,
            ident,
            "decide",
            f"perf_run:{body.run_id}" if frozen else f"perf_record:{rid}",
            ", ".join(decision["reasons"]),
            {**provenance, "decision": decision},
        )
        # Read back through the verifying path: what was hashed must be what jsonb stored.
        try:
            stored = _detail(conn, "record", ident.project_id, rid)
            if candidate:
                _row(conn, "case", ident.project_id, candidate)
            if frozen:
                _row(conn, "run", ident.project_id, body.run_id)
        except StoredHashMismatch as exc:
            raise HTTPException(
                422,
                detail="evidence is not losslessly storable as PostgreSQL jsonb (for example -0.0 or a "
                f"float of 1e16 or more), so its hashes could not be re-verified: {exc}",
            ) from exc
        return stored


@router.get("/records/{record_id}")
def get_record(record_id: int, request: Request, ident: Identity = Depends(require_identity)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn:
        return _detail(conn, "record", ident.project_id, record_id)


@router.get("/cases")
def cases(
    request: Request,
    state: Literal["pending", "promoted", "discarded"] = "pending",
    after_id: int = 0,
    limit: int = Query(50, ge=1, le=500),
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    with request.app.state.pool.connection() as conn:
        rows = conn.execute(
            "SELECT to_jsonb(t) FROM perf_cases t WHERE project_id=%s AND state=%s "
            "AND id>%s ORDER BY id LIMIT %s",
            (ident.project_id, state, after_id, limit),
        ).fetchall()
        items = [row[0] for row in rows]
        for item in items:
            _verify_case(conn, ident.project_id, item)
    return {"items": items, "next_after_id": items[-1]["id"] if len(items) == limit else None}


@router.get("/cases/{case_id}")
def get_case(case_id: int, request: Request, ident: Identity = Depends(require_identity)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn:
        return _detail(conn, "case", ident.project_id, case_id)


def _decide(request, ident, case_id, state, reason, expected=None):
    with request.app.state.pool.connection() as conn, conn.transaction():
        _enroll(conn, ident)
        conn.execute(
            "SELECT id FROM perf_cases WHERE project_id=%s AND id=%s FOR UPDATE", (ident.project_id, case_id)
        ).fetchone()
        case = _detail(conn, "case", ident.project_id, case_id)
        if case["state"] != "pending":
            raise HTTPException(409, detail="performance case already decided")
        conn.execute(
            "UPDATE perf_cases SET state=%s, expected_behaviour=%s, decided_by=%s, "
            "decision_reason=%s, decided_at=now() WHERE project_id=%s AND id=%s",
            (state, expected, ident.label, reason, ident.project_id, case_id),
        )
        _audit(
            conn,
            ident,
            "promote" if state == "promoted" else "discard",
            f"perf_case:{case_id}",
            reason,
            {
                "contract_sha256": case["contract_sha256"],
                "expected_behaviour": expected,
                "artifacts": case["snapshot"]["artifacts"],
                "source_record_id": case["source_record_id"],
                "scorer_versions": case["snapshot"]["scorer_versions"],
                "snapshot_sha256": case["snapshot_sha256"],
                "baseline_provenance_sha256": case["snapshot"]["baseline_provenance_sha256"],
            },
        )
        return _detail(conn, "case", ident.project_id, case_id)


@router.post("/cases/{case_id}/promote")
def promote(
    case_id: int,
    body: PromoteBody,
    request: Request,
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    return _decide(request, ident, case_id, "promoted", body.reason, body.expected_behaviour)


@router.post("/cases/{case_id}/discard")
def discard(
    case_id: int,
    body: DecisionBody,
    request: Request,
    ident: Identity = Depends(require_identity),  # noqa: B008
) -> dict:
    return _decide(request, ident, case_id, "discarded", body.reason)


@router.post("/runs", status_code=201)
def create_run(body: RunBody, request: Request, ident: Identity = Depends(require_identity)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn, conn.transaction():
        _enroll(conn, ident)
        if body.case_id is None:
            rows = conn.execute(
                "SELECT id FROM perf_cases WHERE project_id=%s AND state='promoted' ORDER BY id",
                (ident.project_id,),
            ).fetchall()
            if len(rows) > 1:
                raise HTTPException(409, detail="multiple performance contracts: choose case_id explicitly")
            case = _detail(conn, "case", ident.project_id, rows[0][0]) if rows else None
        else:
            case = _detail(conn, "case", ident.project_id, body.case_id)
            if case["state"] != "promoted":
                raise HTTPException(409, detail="performance case must be promoted")
        snapshot = {"k": body.k, "min_passes": body.min_passes}
        if case:
            snapshot.update(
                case_id=case["id"],
                case_snapshot_sha256=case["snapshot_sha256"],
                **case["snapshot"],
                expected_behaviour=case["expected_behaviour"],
                approved_by=case["decided_by"],
                approved_at=case["decided_at"],
                approval_reason=case["decision_reason"],
            )
        result = asdict(infrastructure_decision("empty_performance_suite")) if case is None else None
        snapshot_hash = document_sha256(snapshot)
        run_id = conn.execute(
            "INSERT INTO perf_runs (project_id, case_id, k, min_passes, snapshot, snapshot_sha256, "
            "created_by, state, exit_code, result, finished_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, "
            "CASE WHEN %s THEN now() ELSE NULL END) RETURNING id",
            (
                ident.project_id,
                case["id"] if case else None,
                body.k,
                body.min_passes,
                Jsonb(snapshot),
                snapshot_hash,
                ident.label,
                "running" if case else "error",
                None if case else 2,
                Jsonb(result) if result else None,
                case is None,
            ),
        ).fetchone()[0]
        _audit(
            conn,
            ident,
            "run",
            f"perf_run:{run_id}",
            "freeze promoted performance workload",
            {"case_id": case["id"] if case else None, "snapshot_sha256": snapshot_hash},
        )
        if result:
            _audit(conn, ident, "condition_invalid", f"perf_run:{run_id}", "empty_performance_suite", {})
            _audit(conn, ident, "decide", f"perf_run:{run_id}", "empty_performance_suite", result)
        return _detail(conn, "run", ident.project_id, run_id)


@router.get("/runs/{run_id}")
def get_run(run_id: int, request: Request, ident: Identity = Depends(require_identity)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn:
        return _detail(conn, "run", ident.project_id, run_id)


@router.get("/diff/{run_a}/{run_b}")
def diff(run_a: int, run_b: int, request: Request, ident: Identity = Depends(require_identity)) -> dict:  # noqa: B008
    with request.app.state.pool.connection() as conn:
        a, b = (_detail(conn, "run", ident.project_id, run_id) for run_id in (run_a, run_b))
    if a["state"] == "running" or b["state"] == "running":
        raise HTTPException(409, detail="performance diff requires decided runs")
    ca, cb = (r["snapshot"].get("contract_snapshot") for r in (a, b))
    if ca is None or ca != cb:
        raise HTTPException(409, detail="performance diff requires the same frozen contract")
    ra, rb = (r["result"]["run_median_rate"] for r in (a, b))
    return {
        "run_a": a["id"],
        "run_b": b["id"],
        "state_a": a["state"],
        "state_b": b["state"],
        "exit_a": a["exit_code"],
        "exit_b": b["exit_code"],
        "rate_a": ra,
        "rate_b": rb,
        "ratio_b_over_a": rb / ra if ra and rb is not None else None,
        **{f"{name}_{side}": run[name] for name in SIGNALS for side, run in (("a", a), ("b", b))},
        "contract_sha256": ca["contract_sha256"],
        "informational": True,
    }
