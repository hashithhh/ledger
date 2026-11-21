"""Thin HTTP performance commands; base client install, no Docker/server imports.

`record` imports owner-collected evidence. `run --evidence` freezes a case and
submits a fresh external capture; it does not launch inference. Gate 4 owner
runners will perform real replay. Stored timings are never claimed as new work.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ledger.perf_labels import refuse_rehearsal


def add_parser(sub) -> None:
    perf = sub.add_parser("perf", allow_abbrev=False, help="review and evaluate performance evidence")
    commands = perf.add_subparsers(dest="perf_cmd", required=True)
    record = commands.add_parser(
        "record", allow_abbrev=False, help="import complete owner-collected evidence JSON"
    )
    record.add_argument(
        "evidence", help="JSON containing contract_snapshot, evidence and artifact references"
    )
    record.add_argument("--json", action="store_true")
    pending = commands.add_parser("pending", allow_abbrev=False)
    pending.add_argument("--json", action="store_true")
    show = commands.add_parser("show", allow_abbrev=False)
    show.add_argument("case_id", type=int)
    show.add_argument("--json", action="store_true")
    promote = commands.add_parser("promote", allow_abbrev=False)
    promote.add_argument("case_id", type=int)
    promote.add_argument("--expected", required=True)
    promote.add_argument("--reason", required=True)
    discard = commands.add_parser("discard", allow_abbrev=False)
    discard.add_argument("case_id", type=int)
    discard.add_argument("--reason", required=True)
    run = commands.add_parser(
        "run",
        allow_abbrev=False,
        help="freeze a promoted case and import fresh external evidence; launches no inference",
    )
    run.add_argument("--case-id", type=int)
    run.add_argument("--evidence", required=True)
    run.add_argument("--json", action="store_true")
    diff = commands.add_parser(
        "diff", allow_abbrev=False, help="informational comparison of same-contract runs"
    )
    diff.add_argument("run_a", type=int)
    diff.add_argument("run_b", type=int)
    diff.add_argument("--json", action="store_true")


def _read(path: str) -> dict:
    body = json.loads(
        Path(path).read_text(encoding="utf-8-sig"),
        parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"nonfinite JSON: {value}")),
    )
    if not isinstance(body, dict):
        raise ValueError("evidence file must contain an object")
    refuse_rehearsal(body)
    return body


def _display(got: dict, args) -> None:
    if getattr(args, "json", False):
        print(json.dumps(got, indent=1, allow_nan=False))
        return
    if "decision" in got:
        result = got["decision"]
        print(f"Performance record #{got['id']}: {result['state'].upper()} (exit {result['exit_code']})")
        print("Reasons: " + ", ".join(result["reasons"]))
        print(f"Attempt rates (tokens/s): {result['attempt_rates']}; median: {result['run_median_rate']}")
        print(f"Attempt pass decisions: {result['attempt_passes']}; signals: {result['signals']}")
        low = any(s.get("low_confidence") for s in got["scorers"]["attempts"])
        if low:
            print("Low confidence: cold or low-sample scoring; inspect the stored rationale.")
        if got.get("case_id"):
            print(f"Pending performance case #{got['case_id']}; explicit review is required.")
    elif got.get("informational"):
        print(f"Performance run #{got['run_a']} ({got['state_a']}) -> #{got['run_b']} ({got['state_b']})")
        print(f"Decode median (tokens/s): {got['rate_a']} -> {got['rate_b']}; ratio: {got['ratio_b_over_a']}")
    else:
        # Cases include the frozen pins, artifact references, conditions and reviewer decision.
        print(json.dumps(got, indent=1, allow_nan=False))


def dispatch(client, args) -> int:
    try:
        if args.perf_cmd == "record":
            got = client.request("POST", "/v1/perf/records", json=_read(args.evidence))
        elif args.perf_cmd == "run":
            body = _read(args.evidence)  # A missing file must not create an abandoned run.
            if body.get("run_id") is not None or body.get("propose"):
                raise ValueError("run evidence must be fresh, unassigned and must not propose a new baseline")
            params = {"case_id": args.case_id} if args.case_id is not None else {}
            run = client.request("POST", "/v1/perf/runs", json=params)
            if run["state"] != "running":
                _display(run, args)
                return 2  # Empty performance suites never pass.
            body["run_id"] = run["id"]
            got = client.request("POST", "/v1/perf/records", json=body)
            got["run"] = client.request("GET", f"/v1/perf/runs/{run['id']}")
        elif args.perf_cmd == "diff":
            got = client.request("GET", f"/v1/perf/diff/{args.run_a}/{args.run_b}")
        elif args.perf_cmd == "pending":
            got = client.request("GET", "/v1/perf/cases", params={"limit": 500})
        elif args.perf_cmd == "show":
            got = client.request("GET", f"/v1/perf/cases/{args.case_id}")
        else:
            body = {"reason": args.reason}
            if args.perf_cmd == "promote":
                body["expected_behaviour"] = args.expected
            got = client.request("POST", f"/v1/perf/cases/{args.case_id}/{args.perf_cmd}", json=body)
        _display(got, args)
        return got["decision"]["exit_code"] if "decision" in got else 0
    except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
        print(f"error: performance evidence/response: {exc}", file=sys.stderr)
        return 2
