"""The CI gate's decision rules, as pure functions (vault 4.1-4.3).

An attempt's outcome: pass (scored >= case threshold), fail (scored below it, or the agent crashed),
error (the scorer could not score it: dead job), pending (not submitted or not scored yet).

A case needs `min_passes` passing attempts out of `k` (flake policy, ADR-018):
- pass     as soon as `min_passes` attempts passed
- fail     as soon as `min_passes` is out of reach even if every open or errored attempt had passed
- error    everything resolved, and the errored attempts are what decided it (never a silent pass)
- pending  otherwise

A run: running while any case is pending; else regressed if any case failed, else error if any case
errored, else passed (ADR-019: a confirmed regression outranks an infra error).
"""

from __future__ import annotations

OUTCOMES = ("pass", "fail", "error", "pending")
DEFAULT_K = 3  # attempts per case (ADR-018)


def default_min_passes(k: int) -> int:
    """Flake policy (ADR-018): a strict majority of the k attempts must pass (2 of 3)."""
    return k // 2 + 1


def case_verdict(outcomes: list[str], k: int, min_passes: int) -> str:
    padded = list(outcomes) + ["pending"] * (k - len(outcomes))
    passes, errors, pending = padded.count("pass"), padded.count("error"), padded.count("pending")
    if passes >= min_passes:
        return "pass"
    if passes + pending + errors < min_passes:
        return "fail"
    if pending:
        return "pending"
    return "error"


def run_state(case_verdicts: list[str]) -> str:
    if "pending" in case_verdicts:
        return "running"
    if "fail" in case_verdicts:
        return "regressed"
    if "error" in case_verdicts:
        return "error"
    return "passed"
