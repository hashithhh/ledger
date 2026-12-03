"""`ledger`: a thin command-line client over the Ledger HTTP API (needs only httpx).

    ledger pending [--json]                                   pending candidate cases
    ledger show CASE_ID                                       one case: snapshot, score, draft
    ledger promote CASE_ID --expected TEXT --reason TEXT [--input TEXT]
                                                              promote (ADR-005: expected behaviour required;
                                                              --input: the question to replay, required for a
                                                              case from a metadata-only project, ADR-013b)
    ledger discard CASE_ID --reason TEXT                      discard
    ledger run (--agent-url URL | --agent mod:fn) [--documents workload.json] [--k N] [--report f.json]
                                                              the CI gate: exit 0 pass, 1 regression, 2 error
    ledger diff RUN_A RUN_B                                   per-case verdict changes between two gate runs

Global: --url (env LEDGER_URL, default http://127.0.0.1:8080), --api-key-env (default LEDGER_API_KEY:
the NAME of the variable holding the key; the key is never taken from argv), --retries.
Exit codes (4.3 contract): 0 ok, 1 regression found (ledger run), 2 judge/infra/API failure.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from ledger.client import LedgerClient, LedgerError
from ledger.perf_cli import add_parser as add_perf_parser
from ledger.perf_cli import dispatch as dispatch_perf

EXIT_OK, EXIT_REGRESSION, EXIT_INFRA = 0, 1, 2


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ledger", description=__doc__.split("\n\n")[0], allow_abbrev=False)
    p.add_argument("--url", default=os.environ.get("LEDGER_URL", "http://127.0.0.1:8080"))
    p.add_argument("--api-key-env", default="LEDGER_API_KEY", help="NAME of the env var holding the key")
    p.add_argument("--retries", type=int, default=4, help="retries on 429/5xx/network errors")
    sub = p.add_subparsers(dest="cmd", required=True)
    pending = sub.add_parser("pending", allow_abbrev=False)
    pending.add_argument("--json", action="store_true")
    show = sub.add_parser("show", allow_abbrev=False)
    show.add_argument("case_id", type=int)
    promote = sub.add_parser("promote", allow_abbrev=False)
    promote.add_argument("case_id", type=int)
    promote.add_argument("--expected", required=True, help="the expected behaviour (rubric) for this case")
    promote.add_argument("--reason", required=True)
    promote.add_argument(
        "--input", default=None, help="the question to replay (only for a case from a metadata-only project)"
    )
    discard = sub.add_parser("discard", allow_abbrev=False)
    discard.add_argument("case_id", type=int)
    discard.add_argument("--reason", required=True)
    run = sub.add_parser(
        "run", allow_abbrev=False, help="re-run the promoted suite against the agent (CI gate)"
    )
    who = run.add_mutually_exclusive_group(required=True)
    who.add_argument("--agent-url", help="POST {question_id, question} -> {output, ...}")
    who.add_argument("--agent", help="module:function taking (question, documents)")
    run.add_argument("--documents", help="workload JSON whose documents are passed to a callable agent")
    run.add_argument("--k", type=int, default=None, help="attempts per case (server default: flake policy)")
    run.add_argument("--min-passes", type=int, default=None, help="passing attempts a case needs")
    run.add_argument("--label", default=None)
    run.add_argument("--timeout", type=float, default=600.0, help="seconds to wait for scoring")
    run.add_argument("--poll", type=float, default=1.0)
    run.add_argument("--report", default=None, help="write the final run as JSON here")
    run.add_argument("--github", action="store_true", help="GitHub annotations, step summary and outputs")
    diff = sub.add_parser("diff", allow_abbrev=False, help="what changed between two gate runs")
    diff.add_argument("run_a", type=int)
    diff.add_argument("run_b", type=int)
    add_perf_parser(sub)
    return p


def _print_case_line(c: dict) -> None:
    dups = f"  +{c['duplicates']} duplicates" if c.get("duplicates") else ""
    print(f"#{c['id']}  {c['scorer']}  {c['score_value']} < {c['threshold']}  "
          f"{c['trace_id']} turn {c['turn_index']}{dups}")  # fmt: skip


def _print_case(c: dict) -> None:
    snap = c["snapshot"]
    score = snap["score"]
    print(f"Case #{c['id']}  state={c['state']}  trace {snap['trace_id']} turn {snap['turn_index']}")
    flag = "  (low confidence)" if score.get("low_confidence") else ""
    print(f"Failing score: {score['scorer']} = {score['value']}{flag}")
    print(f"Rationale: {score['rationale']}")
    if snap.get("content_stored"):
        print(f"Question: {snap.get('input')}")
        for i, ctx in enumerate(snap.get("retrieved_context") or [], 1):
            print(f"Context [{i}]: {ctx}")
        for call in snap.get("tool_calls") or []:
            err = f"  error: {call['error']}" if call.get("error") else ""
            print(f"Tool call: {call['name']} {json.dumps(call.get('arguments', {}))}{err}")
        print(f"Answer: {snap.get('output')}")
    else:
        print("This project stores metadata only (ADR-013): no question, answer or context.")
        print("To promote it, supply the question the gate should replay: ledger promote ID ... --input TEXT")
    print(f"Expected behaviour draft: {c['expected_behaviour_draft']}")
    if c.get("expected_behaviour"):
        print(f"Expected behaviour: {c['expected_behaviour']}")


RESULT_FIELDS = ("output", "retrieved_context", "tool_calls", "tools", "model", "expected_min_steps")
TOOL_CALL_FIELDS = ("name", "arguments", "result", "error", "duration_ms")
EXIT_FOR_STATE = {"passed": EXIT_OK, "regressed": EXIT_REGRESSION, "error": EXIT_INFRA}


def _attempt_payload(case_id: int, attempt: int, agent, question: dict, documents: dict) -> dict:
    payload: dict = {"case_id": case_id, "attempt": attempt}
    try:
        result = agent(question, documents)
    except Exception as exc:  # noqa: BLE001 - an agent crash is a failed attempt, recorded as such
        payload["agent_error"] = f"{type(exc).__name__}: {exc}"[:2000]
        return payload
    for key in RESULT_FIELDS:
        if isinstance(result, dict) and result.get(key) is not None:
            payload[key] = result[key]
    if "tool_calls" in payload:
        payload["tool_calls"] = [{k: c[k] for k in TOOL_CALL_FIELDS if k in c} for c in payload["tool_calls"]]
    return payload


def _attempt_text(a: dict) -> str:
    if a["agent_error"]:
        return "agent error"
    if a["value"] is not None:
        return str(a["value"])
    return a["status"]


def _print_run(run: dict) -> None:
    print(f"Eval run #{run['id']} (k={run['k']}, a case needs {run['min_passes']} passing attempt(s)): "
          f"{run['state'].upper()}")  # fmt: skip
    for case in run["cases"]:
        scores = ", ".join(_attempt_text(a) for a in case["attempts"])
        print(f"  case #{case['case_id']}  {case['scorer']}  {case['verdict'].upper()}  "
              f"threshold {case['threshold']}  attempts: {scores or '-'}")  # fmt: skip
        if case["verdict"] != "pass":
            print(f"      expected behaviour: {case['expected_behaviour']}")
            if case.get("reason"):
                print(f"      reason: {case['reason']}")
    s = run["summary"]
    print(f"{s['passed']} passed, {s['failed']} failed, {s['error']} error, {s['pending']} pending")


def execute_run(
    client, agent, documents: dict, *, k: int | None = None, min_passes: int | None = None,
    label: str | None = None, agent_name: str | None = None, timeout: float = 600.0, poll: float = 1.0,
    between_polls=None, validate_suite=None,
) -> dict:  # fmt: skip
    """The gate: open an eval run, invoke the agent on every case attempt, post the attempts, poll until
    decided (or timeout). Returns the last GET of the run. `client` needs `request(method, path, json=)`;
    `between_polls()` runs before each poll (a harness can drain an in-process worker there)."""
    import time

    body: dict = {"label": label, "agent": agent_name}
    if k is not None:
        body["k"] = k
    if min_passes is not None:
        body["min_passes"] = min_passes
    run = client.request("POST", "/v1/eval-runs", json=body)
    if validate_suite is not None:
        validate_suite(run["cases"])
    for case in run["cases"]:
        if not case["runnable"]:
            continue
        question = {"id": f"case-{case['case_id']}", "question": case["input"]}
        for attempt in range(1, run["k"] + 1):
            payload = _attempt_payload(case["case_id"], attempt, agent, question, documents)
            client.request("POST", f"/v1/eval-runs/{run['id']}/results", json=payload)
    deadline = time.monotonic() + timeout
    while True:
        if between_polls is not None:
            between_polls()
        got = client.request("GET", f"/v1/eval-runs/{run['id']}")
        if got["state"] != "running" or time.monotonic() > deadline:
            return got
        time.sleep(poll)


def cmd_run(client: LedgerClient, args) -> int:
    from ledger.workload import WorkloadError, http_agent, load_agent, load_workload

    try:
        agent = http_agent(args.agent_url) if args.agent_url else load_agent(args.agent)
        documents = load_workload(args.documents).documents if args.documents else {}
    except (WorkloadError, OSError, ImportError, AttributeError, ValueError) as exc:
        print(f"error: cannot load the agent or its documents: {exc}", file=sys.stderr)
        return EXIT_INFRA
    got = execute_run(
        client, agent, documents, k=args.k, min_passes=args.min_passes, label=args.label,
        agent_name=args.agent or args.agent_url, timeout=args.timeout, poll=args.poll,
    )  # fmt: skip
    run = got
    if args.report:
        with open(args.report, "w", encoding="utf-8", newline="\n") as fh:  # LF on every OS
            json.dump(got, fh, indent=1)
    if got["state"] == "running":
        if args.github:
            print(
                f"::error title=Ledger gate::eval run #{run['id']} was not decided within {args.timeout:g} s"
            )
        print(f"error: eval run #{run['id']} not decided within {args.timeout:g} s (is a worker running?)",
              file=sys.stderr)  # fmt: skip
        return EXIT_INFRA
    _print_run(got)
    if args.github:
        from ledger.github import emit

        emit(got)
    return EXIT_FOR_STATE[got["state"]]


def _case_summary(run: dict) -> dict[int, tuple[str, float | None]]:
    out = {}
    for case in run["cases"]:
        values = [a["value"] for a in case["attempts"] if a["value"] is not None]
        out[case["case_id"]] = (case["verdict"], round(sum(values) / len(values), 3) if values else None)
    return out


def cmd_diff(client: LedgerClient, run_a: int, run_b: int) -> int:
    a = client.request("GET", f"/v1/eval-runs/{run_a}")
    b = client.request("GET", f"/v1/eval-runs/{run_b}")
    print(f"Run #{a['id']} ({a['state']}) -> run #{b['id']} ({b['state']})")
    sa, sb = _case_summary(a), _case_summary(b)
    changed = unchanged = 0
    for case_id in sorted(set(sa) | set(sb)):
        va, ma = sa.get(case_id, ("absent", None))
        vb, mb = sb.get(case_id, ("absent", None))
        if va == vb:
            unchanged += 1
            continue
        changed += 1
        print(f"  case #{case_id}: {va} -> {vb}   mean score {ma if ma is not None else '-'} -> "
              f"{mb if mb is not None else '-'}")  # fmt: skip
    print(f"{changed} changed, {unchanged} unchanged")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    key = os.environ.get(args.api_key_env, "")
    if not key:
        print(f"error: set {args.api_key_env} to a Ledger API key", file=sys.stderr)
        return EXIT_INFRA
    try:
        with LedgerClient(args.url, key, max_retries=args.retries) as client:
            if args.cmd == "perf":
                return dispatch_perf(client, args)
            elif args.cmd == "pending":
                items = client.request("GET", "/v1/regressions/pending", params={"limit": 500})["items"]
                if args.json:
                    print(json.dumps(items, indent=1))
                elif not items:
                    print("No pending cases.")
                else:
                    for c in items:
                        _print_case_line(c)
            elif args.cmd == "show":
                _print_case(client.request("GET", f"/v1/regressions/{args.case_id}"))
            elif args.cmd == "run":
                return cmd_run(client, args)
            elif args.cmd == "diff":
                return cmd_diff(client, args.run_a, args.run_b)
            elif args.cmd == "promote":
                body = {"expected_behaviour": args.expected, "reason": args.reason}
                if args.input is not None:
                    body["input"] = args.input
                c = client.request("POST", f"/v1/regressions/{args.case_id}/promote", json=body)
                print(f"Case #{c['id']} promoted by {c['decided_by']}.")
            else:
                c = client.request(
                    "POST", f"/v1/regressions/{args.case_id}/discard", json={"reason": args.reason}
                )
                print(f"Case #{c['id']} discarded by {c['decided_by']}.")
    except LedgerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INFRA
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
