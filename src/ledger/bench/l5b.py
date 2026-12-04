"""Twenty gates on the same reviewed suite and unchanged Nexus deployment (ADR-018)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

from ledger.adapters.nexus_agent import NexusQueryAgent
from ledger.cli import execute_run
from ledger.client import LedgerClient

TRIALS = 20
ATTEMPTS = 3
TOKENS_PER_ANSWER = 2_300
DAILY_TOKENS = 200_000
FREE_TIER_MIN_INTERVAL = 21


def free_tier_plan(cases: int) -> dict:
    if cases < 1:
        raise ValueError("case count must be positive")
    calls_per_trial = cases * ATTEMPTS
    calls = TRIALS * calls_per_trial
    tokens = calls * TOKENS_PER_ANSWER
    calls_per_day = DAILY_TOKENS // TOKENS_PER_ANSWER
    trials_per_day = calls_per_day // calls_per_trial
    return dict(
        cases=cases,
        calls_per_trial=calls_per_trial,
        calls=calls,
        tokens=tokens,
        token_budget_days=(tokens + DAILY_TOKENS - 1) // DAILY_TOKENS,
        whole_request_days=(calls + calls_per_day - 1) // calls_per_day,
        trials_per_day=trials_per_day,
        whole_trial_days=(TRIALS + trials_per_day - 1) // trials_per_day if trials_per_day else None,
        min_interval_seconds=FREE_TIER_MIN_INTERVAL,
    )


def suite_hash(cases):
    if not cases or any(c["scorer"] != "task_completion" or not c["runnable"] for c in cases):
        raise ValueError("L5b needs a nonempty, runnable, task-completion-only promoted suite")
    fields = ("case_id", "input", "expected_behaviour", "scorer", "scorer_version", "threshold")
    suite = [{k: c[k] for k in fields} for c in sorted(cases, key=lambda c: c["case_id"])]
    return hashlib.sha256(json.dumps(suite, sort_keys=True).encode()).hexdigest()


def trial(client, agent, number, revision, expected_suite=None, *, planned_cases=None):
    def validate(cases):
        observed = suite_hash(cases)
        if expected_suite and observed != expected_suite:
            raise ValueError("suite changed since trial 1")
        if planned_cases is not None and len(cases) != planned_cases:
            raise ValueError(f"quota plan expects {planned_cases} promoted cases, found {len(cases)}")

    if not agent.model:
        raise ValueError("set NEXUS_MODEL to the deployed stochastic model")
    models = set()
    next_call = 0.0

    def query(question, documents):
        nonlocal next_call
        if planned_cases is not None:
            time.sleep(max(0.0, next_call - time.monotonic()))
            next_call = time.monotonic() + FREE_TIER_MIN_INTERVAL
        result = agent(question, documents)
        models.add(result["model"])
        return result

    run = execute_run(
        client,
        query,
        {},
        k=ATTEMPTS,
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
        or any(len(c["attempts"]) != ATTEMPTS for c in cases)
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
        k=ATTEMPTS,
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
    plan = sub.add_parser("plan", help="estimate the Nexus call and token budget without contacting services")
    plan.add_argument("--cases", required=True, type=int)
    for cmd in ("local", "trial", "report"):
        subparser = sub.add_parser(cmd)
        subparser.add_argument("--out-dir", required=True, type=Path)
        if cmd == "trial":
            subparser.add_argument("--number", type=int, required=True, choices=range(1, TRIALS + 1))
            subparser.add_argument("--free-tier-cases", type=int, help="pace a CI trial for this suite size")
    args = parser.parse_args(argv)
    if args.cmd == "plan":
        if args.cases < 1:
            parser.error("--cases must be positive")
        print(json.dumps(free_tier_plan(args.cases)))
        return 0
    planned_cases = getattr(args, "free_tier_cases", None)
    if planned_cases is not None and (
        planned_cases < 1 or not free_tier_plan(planned_cases)["trials_per_day"]
    ):
        parser.error("--free-tier-cases must fit at least one full trial in the estimated daily budget")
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
            row = trial(client, agent, i, revision, expected, planned_cases=planned_cases)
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
