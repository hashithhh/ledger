import pytest

from ledger.bench import l5b


def trial_rows():
    return [
        {
            "trial": i,
            "run_id": i + 25,
            "ci_run": str(i),
            "state": "passed",
            "k": 3,
            "min_passes": 2,
            "model": "fixture",
            "suite_sha256": "suite",
            "nexus_revision": "ref",
            "ledger_ref": "ref",
            "campaign": "fixture",
        }
        for i in range(1, 21)
    ]


@pytest.mark.parametrize(
    ("blocks", "target", "kill"), [(1, True, False), (2, False, False), (4, False, False), (5, False, True)]
)
def test_registered_thresholds(blocks, target, kill):
    rows = trial_rows()
    for row in rows[:blocks]:
        row["state"] = "regressed"
    assert l5b.summarize(rows) == {
        "trials": 20,
        "false_blocks": blocks,
        "rate": blocks / 20,
        "target_met": target,
        "kill": kill,
        "ci": True,
    }


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("ci_run", "1"),
        ("ci_run", None),
        ("nexus_revision", "other"),
        ("suite_sha256", "different"),
        ("state", "incomplete"),
        ("run_id", 26),
        ("trial", 1),
    ],
)
def test_incomparable_campaign_has_no_rate(key, bad):
    rows = trial_rows()
    rows[-1][key] = bad
    with pytest.raises(ValueError):
        l5b.summarize(rows)


def test_wrong_or_empty_suite_refused_before_model_calls():
    for cases in ([], [{"runnable": True, "scorer": "groundedness"}]):
        with pytest.raises(ValueError, match="task-completion-only"):
            l5b.suite_hash(cases)


@pytest.mark.parametrize(
    ("cases", "calls", "tokens", "token_days", "request_days", "trial_days"),
    [(1, 60, 138000, 1, 1, 1), (10, 600, 1380000, 7, 7, 10), (204, 12240, 28152000, 141, 143, None)],
)
def test_free_tier_plan(cases, calls, tokens, token_days, request_days, trial_days):
    plan = l5b.free_tier_plan(cases)
    assert plan["calls"] == calls
    assert plan["tokens"] == tokens
    assert plan["token_budget_days"] == token_days
    assert plan["whole_request_days"] == request_days
    assert plan["whole_trial_days"] == trial_days
