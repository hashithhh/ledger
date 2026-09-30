"""Flake policy (vault 4.2, ADR-018) and run-state precedence (vault 4.3, ADR-019): pure rules.

Default: k = 3 attempts per case; a case passes with a majority (>= 2 of 3) of passing attempts.
"""

import pytest
from conftest import make_client, make_project

from ledger.gate import DEFAULT_K, case_verdict, default_min_passes, run_state


def test_default_policy_is_three_attempts_majority_passes():
    assert DEFAULT_K == 3 and default_min_passes(3) == 2


@pytest.mark.parametrize("k,expected", [(1, 1), (2, 2), (3, 2), (4, 3), (5, 3), (20, 11)])
def test_majority_is_strictly_more_than_half(k, expected):
    assert default_min_passes(k) == expected


@pytest.mark.parametrize(
    "outcomes,verdict",
    [
        (["pass", "pass"], "pass"),  # decided early: the third attempt cannot change it
        (["fail", "fail"], "fail"),  # decided early
        (["pass", "fail"], "pending"),
        (["pass", "fail", "pass"], "pass"),  # one flaky failure does not block
        (["fail", "pass", "fail"], "fail"),  # a regression hitting 2/3 attempts blocks
        (["pass", "fail", "error"], "error"),  # the unscored attempt would have decided it
        (["fail", "error", "error"], "error"),
        (["fail", "fail", "error"], "fail"),  # already decided without the error
        (["pass", "pass", "error"], "pass"),
        ([], "pending"),
    ],
)
def test_case_verdicts_under_the_default_policy(outcomes, verdict):
    assert case_verdict(outcomes, 3, 2) == verdict


def test_strict_policy_is_available_per_run():
    assert case_verdict(["pass", "pass", "fail"], 3, 3) == "fail"
    assert case_verdict(["pass"], 1, 1) == "pass"


@pytest.mark.parametrize(
    "verdicts,state",
    [
        ([], "passed"),
        (["pass", "pass"], "passed"),
        (["pass", "pending"], "running"),
        (["fail", "pending"], "running"),  # wait for the whole suite before deciding
        (["pass", "fail"], "regressed"),
        (["pass", "error"], "error"),
        (["fail", "error"], "regressed"),  # a confirmed regression outranks an infra error (ADR-019)
    ],
)
def test_run_state(verdicts, state):
    assert run_state(verdicts) == state


def test_a_run_uses_the_default_policy_unless_told_otherwise(db_url):
    _, key = make_project(db_url, "demo", store_content=True)
    h = {"Authorization": f"Bearer {key}"}
    with make_client(db_url) as client:
        default = client.post("/v1/eval-runs", json={}, headers=h).json()
        strict = client.post("/v1/eval-runs", json={"k": 3, "min_passes": 3}, headers=h).json()
        assert client.post("/v1/eval-runs", json={"k": 2, "min_passes": 3}, headers=h).status_code == 422
    assert (default["k"], default["min_passes"]) == (3, 2)
    assert (strict["k"], strict["min_passes"]) == (3, 3)
