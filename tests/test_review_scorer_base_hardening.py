"""DRAFT (Claude, branch draft/owner-fixes, 2026-10-04, run 7 Task 4) - owner must review and adopt.

scorers/base.py hardening: the rationale gets the same storability check as details (NUL, lone surrogate)
and raises InvalidScore; details are deep-copied at construction so mutating the caller's dict afterwards
cannot change a validated Score. Judge-origin rationale problems stay retryable
(tests/test_judge_retry_semantics.py).
"""

import psycopg
import pytest
from test_judge_retry_semantics import seed_turn

from ledger.config import Settings
from ledger.db import make_pool
from ledger.scorers.base import InvalidScore, NotScorable, Score
from ledger.scoring import build_handler
from ledger.worker import run_once


@pytest.mark.parametrize(
    "rationale", ["FAKE\x00rationale", "FAKE\ud800", "\udfffFAKE"], ids=["NUL", "hi", "lo"]
)
def test_unstorable_rationale_is_an_invalid_score(rationale):
    with pytest.raises(InvalidScore, match="rationale contains") as info:
        Score(0.5, rationale, False)
    assert isinstance(info.value, NotScorable) and isinstance(info.value, ValueError)
    str(info.value).encode("utf-8")  # the message (jobs.last_error) is itself storable


def test_ordinary_rationales_are_untouched():
    for r in ("FAKE ok", "café ✓ — 3/5 checks", "line one\nline two\ttabbed"):
        assert Score(0.5, r, False).rationale == r


def test_mutating_the_original_details_does_not_change_the_score():
    original = {"problems": ["FAKE a"], "usage": {"total_tokens": 10}, "t": (1, 2)}
    s = Score(0.5, "FAKE", False, original)
    original["problems"].append("FAKE b")
    original["usage"]["total_tokens"] = object()
    original["new"] = float("nan")
    assert s.details == {"problems": ["FAKE a"], "usage": {"total_tokens": 10}, "t": (1, 2)}
    assert s.details is not original and s.details["usage"] is not original["usage"]


def test_a_programmatic_scorer_with_an_unstorable_rationale_dies_at_attempt_1(db_url, monkeypatch):
    from ledger.scorers.programmatic import PathEfficiencyScorer

    calls = []

    def bad(self, turn):
        calls.append(1)
        return Score(0.5, "FAKE\x00rationale", False)

    monkeypatch.setattr(PathEfficiencyScorer, "score", bad)
    seed_turn(db_url, scorer="path_efficiency", max_attempts=3)
    s = Settings(
        database_url=db_url, scorers=("path_efficiency",), retry_backoff_s=0, visibility_timeout_s=300
    )
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        for _ in range(10):
            if not run_once(pool, handler, "prog", s):
                break
    with psycopg.connect(db_url) as conn:
        state, attempts, last_error = conn.execute("SELECT state, attempts, last_error FROM jobs").fetchone()
    assert (calls, state, attempts) == ([1], "dead", 1)
    assert last_error.startswith("NotScorable: rationale contains U+0000")
