"""Twenty gates on the same reviewed suite and unchanged Nexus deployment (ADR-018)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from ledger.adapters.nexus_agent import NexusQueryAgent
from ledger.cli import execute_run
from ledger.client import LedgerClient

TRIALS = 20


def suite_hash(cases):
    if not cases or any(c["scorer"] != "task_completion" or not c["runnable"] for c in cases):
        raise ValueError("L5b needs a nonempty, runnable, task-completion-only promoted suite")
    fields = ("case_id", "input", "expected_behaviour", "scorer", "scorer_version", "threshold")
    suite = [{k: c[k] for k in fields} for c in sorted(cases, key=lambda c: c["case_id"])]
    return hashlib.sha256(json.dumps(suite, sort_keys=True).encode()).hexdigest()


def trial(client, agent, number, revision, expected_suite=None):
    def validate(cases):
        observed = suite_hash(cases)
        if expected_suite and observed != expected_suite:
            raise ValueError("suite changed since trial 1")

    if not agent.model:
        raise ValueError("set NEXUS_MODEL to the deployed stochastic model")
    models = set()

    def query(question, documents):
        result = agent(question, documents)
        models.add(result["model"])
        return result

    run = execute_run(
        client,
        query,
        {},
        k=3,
        min_passes=2,
        label=f"l5b-{number}",
        agent_name=revision,
        validate_suite=validate,
    )
    cases = run["cases"]
    state = run["state"]
    # Authentication failures and scorer failures cannot measure stochastic false blocks.
    statuses = {a["status"] for c in cases for a in c["attempts"]}
    if (
        state not in {"passed", "regressed"}
        or models != {agent.model}
        or not statuses <= {"scored", "pending"}
        or any(len(c["attempts"]) != 3 for c in cases)
    ):
        state = "incomplete"
    return dict(
        trial=number,
        run_id=run["id"],
        gate_state=run["state"],
        state=state,
        cases=len(cases),
        suite_sha256=suite_hash(cases),
        nexus_revision=revision,
        model=agent.model,
        models_reported=sorted(models),
        attempt_statuses=sorted(statuses),
        scorer_versions=sorted({c["scorer_version"] for c in cases}),
        k=3,
        min_passes=2,
    )


def summarize(rows):
    if sorted(r["trial"] for r in rows) != list(range(1, TRIALS + 1)):
        raise ValueError("need distinct trials 1 through 20")
    if len({r["run_id"] for r in rows}) != TRIALS:
        raise ValueError("duplicate gate run")
    for key in ("suite_sha256", "nexus_revision", "model", "k", "min_passes", "ledger_ref", "campaign"):
        if len({row.get(key) for row in rows}) != 1:
            raise ValueError(f"{key} changed between trials")
    if any(row["state"] not in {"passed", "regressed"} for row in rows):
        raise ValueError("incomplete trial: no rate")
    if any(row.get("ci_run") for row in rows):
        if len({r["ci_run"] for r in rows if r.get("ci_run")}) != TRIALS:
            raise ValueError("need 20 distinct CI runs")
    blocks = sum(row["state"] == "regressed" for row in rows)
    return dict(
        trials=TRIALS,
        false_blocks=blocks,
        rate=blocks / TRIALS,
        target_met=blocks <= 1,
        kill=blocks > 4,
        ci=bool(rows[0].get("ci_run")),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("local", "trial", "report"):
        subparser = sub.add_parser(cmd)
        subparser.add_argument("--out-dir", required=True, type=Path)
        if cmd == "trial":
            subparser.add_argument("--number", type=int, required=True, choices=range(1, TRIALS + 1))
    args = parser.parse_args(argv)
    path = args.out_dir
    if args.cmd == "report":
        print(json.dumps(summarize([json.loads(p.read_bytes()) for p in path.glob("trial-*.json")])))
        return 0
    agent = NexusQueryAgent.from_env()
    revision = os.environ["NEXUS_REVISION"].strip()
    if not revision:
        parser.error("NEXUS_REVISION must identify the unchanged deployment")
    path.mkdir(parents=True, exist_ok=False)
    expected = None
    rows = []
    with LedgerClient(os.environ["LEDGER_URL"], os.environ["LEDGER_API_KEY"], max_retries=0) as client:
        for i in [args.number] if args.cmd == "trial" else range(1, TRIALS + 1):
            row = trial(client, agent, i, revision, expected)
            row.update(
                ci_run=os.getenv("GITHUB_RUN_ID") if args.cmd == "trial" else None,
                campaign=os.getenv("L5B_CAMPAIGN"),
                ledger_ref=os.getenv("GITHUB_SHA"),
            )
            (path / f"trial-{i}.json").write_text(json.dumps(row) + "\n", encoding="utf-8")
            if row["state"] == "incomplete":
                return 2
            expected = row["suite_sha256"]
            rows.append(row)
    if args.cmd == "local":
        print(json.dumps(summarize(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
