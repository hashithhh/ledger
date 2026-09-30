"""`ledger`: a thin command-line client over the Ledger HTTP API (needs only httpx).

    ledger pending [--json]                                   pending candidate cases
    ledger show CASE_ID                                       one case: snapshot, score, draft
    ledger promote CASE_ID --expected TEXT --reason TEXT      promote (ADR-005: expected behaviour required)
    ledger discard CASE_ID --reason TEXT                      discard
    (ledger run / ledger diff: the CI gate, Phase 4)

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
    discard = sub.add_parser("discard", allow_abbrev=False)
    discard.add_argument("case_id", type=int)
    discard.add_argument("--reason", required=True)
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
    print(f"Expected behaviour draft: {c['expected_behaviour_draft']}")
    if c.get("expected_behaviour"):
        print(f"Expected behaviour: {c['expected_behaviour']}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    key = os.environ.get(args.api_key_env, "")
    if not key:
        print(f"error: set {args.api_key_env} to a Ledger API key", file=sys.stderr)
        return EXIT_INFRA
    try:
        with LedgerClient(args.url, key, max_retries=args.retries) as client:
            if args.cmd == "pending":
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
            elif args.cmd == "promote":
                body = {"expected_behaviour": args.expected, "reason": args.reason}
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
