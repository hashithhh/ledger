"""GitHub Actions output for the gate (vault 4.4): the failing cases named in the check.

Workflow commands: https://docs.github.com/actions/reference/workflow-commands-for-github-actions
(escaping rules implemented below: data escapes % CR LF; properties additionally : and ,).
"""

from __future__ import annotations

import os


def escape_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def escape_property(value: str) -> str:
    return escape_data(value).replace(":", "%3A").replace(",", "%2C")


def _attempts(case: dict) -> str:
    parts = []
    for a in case.get("attempts", []):
        if a.get("agent_error"):
            parts.append("agent error")
        elif a.get("value") is not None:
            parts.append(str(a["value"]))
        else:
            parts.append(a.get("status", "?"))
    return ", ".join(parts) or "-"


def annotations(run: dict) -> list[str]:
    lines = []
    for case in run["cases"]:
        name = f"case #{case['case_id']} ({case['scorer']})"
        if case["verdict"] == "fail":
            message = f"expected: {case['expected_behaviour']}; attempts: {_attempts(case)}"
            lines.append(
                f"::error title={escape_property('Ledger regression: ' + name)}::{escape_data(message)}"
            )
        elif case["verdict"] in ("error", "pending"):
            reason = case.get("reason") or "its attempts could not be scored"
            lines.append(
                f"::warning title={escape_property('Ledger could not decide ' + name)}::{escape_data(reason)}"
            )
    return lines


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def summary_markdown(run: dict) -> str:
    s = run["summary"]
    rows = [
        f"## Ledger gate: {run['state'].upper()}",
        "",
        f"Eval run #{run['id']}: {s['passed']} passed, {s['failed']} failed, {s['error']} error "
        f"(k={run['k']}, a case needs {run['min_passes']} passing attempts).",
        "",
        "| Case | Scorer | Verdict | Attempts | Expected behaviour |",
        "|---|---|---|---|---|",
    ]
    for case in run["cases"]:
        verdict = case["verdict"] if case["verdict"] == "pass" else f"**{case['verdict'].upper()}**"
        rows.append(f"| #{case['case_id']} | {case['scorer']} | {verdict} | {_cell(_attempts(case))} | "
                    f"{_cell(case['expected_behaviour'])} |")  # fmt: skip
    return "\n".join(rows) + "\n"


def emit(run: dict) -> None:
    """Print annotations; append the summary and outputs when running inside GitHub Actions."""
    for line in annotations(run):
        print(line)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(summary_markdown(run))
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"state={run['state']}\nrun-id={run['id']}\n")
