"""Scripted-workload runner: drive an agent through a scripted question set and ingest every turn.

    python -m ledger.workload workloads/synthetic-helpdesk.json --run-label r1 \\
        (--agent-url http://127.0.0.1:9000/answer | --agent package.module:function) \\
        --ledger-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY [--limit N]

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
    agent_name: str | None = None,
) -> dict:  # fmt: skip
    if not SAFE.match(run_label):
        raise WorkloadError(f"run_label {run_label!r} must match {SAFE.pattern}")
    questions = workload.questions[:limit] if limit else workload.questions
    report: dict[str, Any] = {
        "workload": workload.name,
        "dataset": workload.dataset,
        "run_label": run_label,
        "questions": len(questions),
        "ingested_new": 0,
        "replayed": 0,
        "conflicts": 0,
        "failed": 0,
        "agent_errors": 0,
        "agent_seconds": 0.0,
    }
    for q in questions:
        start = time.perf_counter()
        result, error = None, None
        try:
            result = agent(q, workload.documents)
        except Exception as exc:  # noqa: BLE001 - an agent failure is data, recorded on the turn
            error = f"{type(exc).__name__}: {exc}"
            report["agent_errors"] += 1
        report["agent_seconds"] += time.perf_counter() - start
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
            continue
        except Exception as exc:  # noqa: BLE001 - counted and reported, the run continues
            report["failed"] += 1
            print(f"ingest failed for {payload['trace_id']}: {exc}", file=sys.stderr)
            continue
        report["replayed" if replayed else "ingested_new"] += 1
    report["agent_seconds"] = round(report["agent_seconds"], 3)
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
        report = run_workload(workload, agent, client, run_label=args.run_label, limit=args.limit,
                              agent_name=args.agent_name)  # fmt: skip
    print(json.dumps(report))
    return 1 if report["failed"] or report["conflicts"] else 0


if __name__ == "__main__":
    sys.exit(main())
