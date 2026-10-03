"""REVIEW tests for scorers/base.py (OWNER-REWRITE draft) and the scorer interface rule: every scorer
returns a Score with a value in [0, 1], a non-empty rationale and a bool low_confidence, on every turn shape.

Added 2026-10-01 (overnight run 3, chunk C). A failing test is a FINDING; base.py is not changed.
A failure in a NON-owner scorer (programmatic.py) is fixed with this file as its regression test.
"""

import math

import pytest

from ledger.scorers.base import Score, TurnView
from ledger.scorers.programmatic import PathEfficiencyScorer, ToolCallCorrectnessScorer


def turn(content_stored=True, calls=None, declared=None, expected_min_steps=None):
    calls = calls or []
    meta = [{"name": c["name"], "error": bool(c.get("error")), "duration_ms": None} for c in calls]
    return TurnView(
        turn_id="t" * 64, project_id=1, content_stored=content_stored,
        input="FAKE q" if content_stored else None, output="FAKE a" if content_stored else None,
        retrieved_context=[] if content_stored else None, tool_calls=calls if content_stored else None,
        tool_calls_meta=meta, tools_declared=declared or [], agent_model=None,
        expected_min_steps=expected_min_steps, metadata={},
    )  # fmt: skip


SEARCH = {"name": "search", "parameters": {"type": "object", "properties": {"q": {"type": "string"}},
                                           "required": ["q"]}}  # fmt: skip
TURNS = {
    "no calls": turn(),
    "metadata-only no calls": turn(content_stored=False),
    "valid call": turn(calls=[{"name": "search", "arguments": {"q": "x"}}], declared=[SEARCH]),
    "schema violation": turn(calls=[{"name": "search", "arguments": {"q": 1}}], declared=[SEARCH]),
    "undeclared tool": turn(calls=[{"name": "other", "arguments": {}}], declared=[SEARCH]),
    "tool error": turn(
        calls=[{"name": "search", "arguments": {"q": "x"}, "error": "timeout"}], declared=[SEARCH]
    ),
    "loop": turn(calls=[{"name": "search", "arguments": {"q": "x"}}] * 6),
    "loop with baseline": turn(calls=[{"name": "search", "arguments": {"q": "x"}}] * 6, expected_min_steps=1),
    "baseline, no calls": turn(expected_min_steps=3),
    "metadata-only loop": turn(content_stored=False, calls=[{"name": "search", "arguments": {}}] * 4),
    "invalid declared schema": turn(calls=[{"name": "search", "arguments": {"q": "x"}}],
                                    declared=[{"name": "search", "parameters": {"type": "no-such-type"}}]),
    "unresolvable $ref in declared schema": turn(
        calls=[{"name": "search", "arguments": {"q": "x"}}],
        declared=[{"name": "search", "parameters": {"$ref": "https://example.invalid/schema.json"}}]),
    "local $ref to a missing definition": turn(
        calls=[{"name": "search", "arguments": {"q": "x"}}],
        declared=[{"name": "search", "parameters": {"$ref": "#/$defs/missing"}}]),
}  # fmt: skip


# Pins the scorer interface rule for both programmatic scorers on every turn shape above.
@pytest.mark.parametrize(
    "scorer", [ToolCallCorrectnessScorer(), PathEfficiencyScorer()], ids=lambda s: s.name
)
@pytest.mark.parametrize("name", list(TURNS))
def test_scorer_always_returns_a_valid_score(scorer, name):
    s = scorer.score(TURNS[name])
    assert isinstance(s, Score)
    assert 0.0 <= s.value <= 1.0 and isinstance(s.rationale, str) and s.rationale.strip()
    assert isinstance(s.low_confidence, bool) and isinstance(s.details, dict)


# Pins: Score rejects non-finite, out-of-range, bool and non-numeric values.
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, -0.01, 1.01, True, "0.5", None])
def test_score_rejects_bad_values(value):
    with pytest.raises((TypeError, ValueError)):
        Score(value, "FAKE rationale", False)


# Pins: blank / non-string rationale and non-bool low_confidence are rejected.
@pytest.mark.parametrize(
    ("rationale", "low"), [("", False), ("   \n", False), (None, False), ("ok", 0), ("ok", None)]
)
def test_score_rejects_bad_rationale_or_flag(rationale, low):
    with pytest.raises((TypeError, ValueError)):
        Score(0.5, rationale, low)


# Pins current behaviour (decision): -0.0 is accepted and kept as a float; ints are coerced to float.
def test_score_accepts_negative_zero_and_coerces_ints():
    assert Score(-0.0, "r", False).value == 0.0
    assert isinstance(Score(1, "r", False).value, float)


# Pins (changed 2026-10-04 on draft/owner-fixes, run 6 Task 2): the owner endorsed validating details at
# construction (F3), replacing the earlier pin "details are not validated; a bad value fails only at
# persist and retries until dead". Unserialisable details now raise a ValueError (InvalidScore) at
# construction. The name is kept so owner_check and earlier reports still match; the owner may rename it.
def test_score_does_not_validate_details_serialisability():
    with pytest.raises(ValueError):
        Score(0.5, "r", False, {"x": object()})
