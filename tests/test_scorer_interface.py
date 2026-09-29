"""ACCEPTANCE TESTS for the scorer interface (vault item 2.2, owner-owned).

The owner rewrites src/ledger/scorers/base.py until these pass. Every score is
(value, rationale, low_confidence): no bare numbers (vault non-goal), value in [0, 1].
"""

import math

import pytest
from fake_judge import FakeJudge

from ledger.scorers import SCORER_NAMES, build_scorers
from ledger.scorers.base import Score, Scorer, TurnView
from ledger.scorers.judge import JudgeClient, JudgeConfig


@pytest.mark.parametrize("value", [0.0, 0.5, 1.0, 1])
def test_score_accepts_values_in_unit_interval(value):
    s = Score(value, "because", False)
    assert s.value == float(value)


@pytest.mark.parametrize("value", [-0.01, 1.01, math.nan, math.inf, True, "0.5", None])
def test_score_rejects_out_of_range_or_non_numeric(value):
    with pytest.raises((TypeError, ValueError)):
        Score(value, "because", False)


@pytest.mark.parametrize("rationale", ["", "   ", None, 3])
def test_score_requires_a_rationale(rationale):
    with pytest.raises((TypeError, ValueError)):
        Score(0.5, rationale, False)


@pytest.mark.parametrize("flag", [None, 0, "yes"])
def test_low_confidence_must_be_bool(flag):
    with pytest.raises(TypeError):
        Score(0.5, "because", flag)


def turn_view(**over) -> TurnView:
    base = dict(
        turn_id="a" * 64,
        project_id=1,
        content_stored=True,
        input="FAKE question?",
        output="FAKE answer.",
        retrieved_context=["FAKE context."],
        tool_calls=[{"name": "search", "arguments": {"q": "x"}, "result": "ok", "error": None}],
        tool_calls_meta=[{"name": "search", "error": False, "duration_ms": None}],
        tools_declared=[{"name": "search", "parameters": {"type": "object", "required": ["q"]}}],
        agent_model="fake-agent",
        expected_min_steps=None,
        metadata={},
    )
    base.update(over)
    return TurnView(**base)


@pytest.fixture
def scorers():
    judge = JudgeClient(
        JudgeConfig(base_url="http://fake/v1", model="fake-judge", temperature=0.3),
        transport=FakeJudge().transport(),
    )
    return build_scorers(SCORER_NAMES, judge=judge)


def test_registry_names_are_unique_and_job_safe(scorers):
    names = [s.name for s in scorers]
    assert len(names) == len(set(names)) == len(SCORER_NAMES)
    assert all(n.replace("_", "").isalnum() and n.islower() for n in names)


def test_every_scorer_declares_version_and_content_needs(scorers):
    for s in scorers:
        assert isinstance(s, Scorer)
        assert isinstance(s.version, str) and s.version
        assert isinstance(s.needs_content, bool)


def test_every_scorer_returns_a_score_with_rationale(scorers):
    for s in scorers:
        result = s.score(turn_view())
        assert isinstance(result, Score), s.name
        assert 0.0 <= result.value <= 1.0 and result.rationale.strip(), s.name


def test_build_scorers_only_builds_what_is_enabled():
    built = build_scorers(("path_efficiency",), judge=None)
    assert [s.name for s in built] == ["path_efficiency"]


def test_llm_scorers_need_a_judge():
    with pytest.raises(ValueError):
        build_scorers(("task_completion",), judge=None)


def test_unknown_scorer_name_is_rejected():
    with pytest.raises(ValueError):
        build_scorers(("vibes",), judge=None)
