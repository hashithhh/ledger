"""Scripted-workload runner: drive an agent through a scripted question set and ingest every turn.

    python -m ledger.workload workloads/synthetic-helpdesk.json --run-label r1 \\
        (--agent-url http://127.0.0.1:9000/answer | --agent package.module:function) \\
        --ledger-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY [--limit N] [--offset N] \\
        [--min-interval SECONDS] [--max-consecutive-errors N]

Pacing and resuming (for a rate-limited agent such as Nexus on a free LLM tier): `--min-interval`
spaces agent calls start-to-start; `--offset` skips the first N questions; `--max-consecutive-errors`
stops after N agent errors in a row (a spent daily quota) instead of burning the rest of the set into
null-output turns. The report's `resume_offset` is where to restart, with a NEW run label (the errored
turns are already ingested under the old one, as data).

Workload file: {"name", "dataset", "documents": [{"id", "title", "text"}],
                "questions": [{"id", "question", "doc_ids"?, "expected"?, ...}]}
`dataset` is mandatory and lands on every trace ("synthetic", "nexus-scripted-workload", ...): the
vault requires every table to say where its turns came from.

Agent contract: `agent(question: dict, documents: dict[id, doc]) -> {"output", "retrieved_context"?,
"tool_calls"?, "tools"?, "model"?, "expected_min_steps"?, "metadata"?}`; over HTTP the runner POSTs
{"question_id", "question"} and expects that JSON back. An agent failure is ingested as a turn with
`output = null` and `metadata.agent_error`, never skipped. Trace ids are
`wl-<workload>-<run_label>-<question id>` and payloads hold nothing run-variable, so re-running a label
with a deterministic agent is an idempotent replay; a non-deterministic agent gets 409s, counted as
`conflicts` (traces are immutable: use a new run label).
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from ledger.client import TraceConflict

SAFE = re.compile(r"^[A-Za-z0-9._:-]{1,60}$")
AGENT_FIELDS = ("output", "retrieved_context", "tool_calls", "tools", "model", "expected_min_steps")

Agent = Callable[[dict, dict], dict]


class WorkloadError(Exception):
    pass


class AgentError(Exception):
    pass


@dataclass(frozen=True)
class Workload:
    name: str
    dataset: str
    documents: dict[str, dict]
    questions: list[dict]


def load_workload(path: str | Path) -> Workload:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    name, dataset = doc.get("name", ""), (doc.get("dataset") or "").strip()
    if not SAFE.match(name):
        raise WorkloadError(f"workload name {name!r} must match {SAFE.pattern}")
    if not dataset:
        raise WorkloadError("workload needs a non-blank 'dataset' label (e.g. 'synthetic')")
    documents = {d["id"]: d for d in doc.get("documents", [])}
    questions = doc.get("questions", [])
    if not questions:
        raise WorkloadError("workload has no questions")
    seen: set[str] = set()
    for q in questions:
        qid = q.get("id", "")
        if not SAFE.match(qid):
            raise WorkloadError(f"question id {qid!r} must match {SAFE.pattern}")
        if qid in seen:
            raise WorkloadError(f"duplicate question id {qid!r}")
        seen.add(qid)
        if not str(q.get("question", "")).strip():
            raise WorkloadError(f"question {qid!r} has no question text")
        for d in q.get("doc_ids", []):
            if d not in documents:
                raise WorkloadError(f"question {qid!r} refers to unknown document {d!r}")
    return Workload(name, dataset, documents, questions)


def http_agent(url: str, timeout: float = 60.0, transport: httpx.BaseTransport | None = None) -> Agent:
    http = httpx.Client(timeout=timeout, transport=transport)

    def agent(question: dict, documents: dict) -> dict:
        try:
            r = http.post(url, json={"question_id": question["id"], "question": question["question"]})
        except httpx.TransportError as exc:
            raise AgentError(f"{type(exc).__name__}: {exc}") from exc
        if r.status_code >= 400:
            raise AgentError(f"agent returned HTTP {r.status_code}")
        return r.json()

    return agent


def load_agent(ref: str) -> Agent:
    module, _, attr = ref.partition(":")
    if not module or not attr:
        raise WorkloadError(f"agent reference {ref!r} must be module:function")
    return getattr(importlib.import_module(module), attr)


def _turn(question: dict, result: dict | None, error: str | None) -> dict:
    result = result or {}
    metadata: dict[str, Any] = {"question_id": question["id"]}  # nothing run-variable: re-runs must replay
    for key in ("fact_id", "expected"):
        if key in question:
            metadata[key] = question[key]
    if error:
        metadata["agent_error"] = error
    if isinstance(result.get("metadata"), dict):
        metadata["agent"] = result["metadata"]  # e.g. the seeded agent's ground truth
    turn: dict[str, Any] = {"turn_index": 0, "input": question["question"], "metadata": metadata}
    for key in AGENT_FIELDS:
        if result.get(key) is not None:
            turn[key] = result[key]
    return turn


def run_workload(
    workload: Workload, agent: Agent, client: Any, *, run_label: str, limit: int | None = None,
    agent_name: str | None = None, offset: int = 0, min_interval: float = 0.0,
    max_consecutive_errors: int | None = None,
    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
) -> dict:  # fmt: skip
    if not SAFE.match(run_label):
        raise WorkloadError(f"run_label {run_label!r} must match {SAFE.pattern}")
    if offset < 0 or offset > len(workload.questions):
        raise WorkloadError(f"offset {offset} is outside 0..{len(workload.questions)}")
    if min_interval < 0 or not math.isfinite(min_interval):
        raise WorkloadError("min_interval must be a non-negative number of seconds")
    if max_consecutive_errors is not None and max_consecutive_errors < 1:
        raise WorkloadError("max_consecutive_errors must be at least 1")
    questions = workload.questions[offset:]
    questions = questions[:limit] if limit else questions
    report: dict[str, Any] = {
        "workload": workload.name,
        "dataset": workload.dataset,
        "run_label": run_label,
        "offset": offset,
        "questions": len(questions),
        "ingested_new": 0,
        "replayed": 0,
        "conflicts": 0,
        "failed": 0,
        "agent_errors": 0,
        "agent_seconds": 0.0,
        "asked": 0,
        "stopped_early": False,
    }
    last_start: float | None = None
    streak_start: int | None = None  # index (into questions) of the first error in the current streak
    for i, q in enumerate(questions):
        if min_interval and last_start is not None:
            wait = min_interval - (clock() - last_start)
            if wait > 0:
                sleep(wait)
        last_start = clock()
        start = time.perf_counter()
        result, error = None, None
        try:
            result = agent(q, workload.documents)
        except Exception as exc:  # noqa: BLE001 - an agent failure is data, recorded on the turn
            error = f"{type(exc).__name__}: {exc}"
            report["agent_errors"] += 1
        report["agent_seconds"] += time.perf_counter() - start
        report["asked"] += 1
        if error is None:
            streak_start = None
        elif streak_start is None:
            streak_start = i
        payload = {
            "trace_id": f"wl-{workload.name}-{run_label}-{q['id']}",
            "agent": agent_name,
            "metadata": {
                "source": "workload",
                "dataset": workload.dataset,
                "workload": workload.name,
                "run_label": run_label,
            },  # fmt: skip
            "turns": [_turn(q, result, error)],
        }
        try:
            _, replayed = client.ingest(payload)
        except TraceConflict:
            report["conflicts"] += 1  # label already used with different agent output: use a new label
        except Exception as exc:  # noqa: BLE001 - counted and reported, the run continues
            report["failed"] += 1
            print(f"ingest failed for {payload['trace_id']}: {exc}", file=sys.stderr)
        else:
            report["replayed" if replayed else "ingested_new"] += 1
        if (
            max_consecutive_errors is not None
            and streak_start is not None
            and i - streak_start + 1 >= max_consecutive_errors
        ):
            report["stopped_early"] = True
            break
    report["agent_seconds"] = round(report["agent_seconds"], 3)
    # Where the next run should start: the first question of a trailing error streak (so those questions
    # are asked again), otherwise the first question not yet asked.
    end = streak_start if streak_start is not None else report["asked"]
    report["resume_offset"] = offset + end
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.workload", allow_abbrev=False)
    p.add_argument("workload")
    p.add_argument("--run-label", required=True)
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--agent-url")
    who.add_argument("--agent", help="module:function")
    p.add_argument("--agent-name", default=None)
    p.add_argument("--ledger-url", required=True)
    p.add_argument("--api-key-env", required=True, help="NAME of the env var holding the Ledger key")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--offset", type=int, default=0, help="skip the first N questions (resume)")
    p.add_argument("--min-interval", type=float, default=0.0,
                   help="seconds between the starts of consecutive agent calls")  # fmt: skip
    p.add_argument("--max-consecutive-errors", type=int, default=None,
                   help="stop after N agent errors in a row (e.g. a spent daily quota)")  # fmt: skip
    args = p.parse_args(argv)
    key = os.environ.get(args.api_key_env, "")
    if not key:
        print("error: the env var named by --api-key-env is empty", file=sys.stderr)
        return 2
    from ledger.client import LedgerClient

    try:
        workload = load_workload(args.workload)
        agent = http_agent(args.agent_url) if args.agent_url else load_agent(args.agent)
    except (WorkloadError, OSError, ValueError, ImportError, AttributeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    with LedgerClient(args.ledger_url, key) as client:
        try:
            report = run_workload(workload, agent, client, run_label=args.run_label, limit=args.limit,
                                  agent_name=args.agent_name, offset=args.offset,
                                  min_interval=args.min_interval,
                                  max_consecutive_errors=args.max_consecutive_errors)  # fmt: skip
        except WorkloadError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    print(json.dumps(report))
    if report["failed"] or report["conflicts"]:
        return 1
    return 3 if report["stopped_early"] else 0  # 3: stopped on an error streak; resume at resume_offset


if __name__ == "__main__":
    sys.exit(main())
