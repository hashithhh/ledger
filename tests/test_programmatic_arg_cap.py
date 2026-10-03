"""tool_call_correctness bounds what it copies from argument values into details and the rationale (run 7).
SYNTHETIC turns only."""

import json

from ledger.scorers.base import TurnView
from ledger.scorers.programmatic import MAX_MESSAGE_CHARS, MAX_PROBLEMS, ToolCallCorrectnessScorer

SPEC = {"name": "lookup", "parameters": {"type": "object", "properties": {"n": {"type": "integer"}}}}


def _turn(calls):
    return TurnView(turn_id="t" * 64, project_id=1, content_stored=True, input="FAKE q", output="FAKE a",
                    retrieved_context=[], tool_calls=calls, tool_calls_meta=[], tools_declared=[SPEC],
                    agent_model=None, expected_min_steps=None, metadata={})  # fmt: skip


def test_an_oversized_invalid_argument_is_truncated_with_a_marker():
    huge = "FAKE" * 500_000  # 2,000,000 characters, invalid for an integer schema
    s = ToolCallCorrectnessScorer().score(_turn([{"name": "lookup", "arguments": {"n": huge}}]))
    (problem,) = s.details["problems"]
    assert "…[truncated " in problem and " chars]" in problem
    assert len(problem) < MAX_MESSAGE_CHARS + 100 and len(s.rationale) < 1_000
    assert s.value == 0.0 and len(json.dumps(s.details)) < 1_000


def test_problems_kept_in_details_are_capped_and_the_rest_counted():
    calls = [{"name": "lookup", "arguments": {"n": "FAKE"}}] * (MAX_PROBLEMS + 25)
    s = ToolCallCorrectnessScorer().score(_turn(calls))
    assert len(s.details["problems"]) == MAX_PROBLEMS and s.details["problems_omitted"] == 25
    assert s.details["n_calls"] == MAX_PROBLEMS + 25 and s.value == 0.0


def test_short_messages_and_small_turns_are_unchanged():
    s = ToolCallCorrectnessScorer().score(_turn([{"name": "lookup", "arguments": {"n": "x"}}]))
    assert s.details["problems"] == ["call 0 'lookup': arguments invalid ('x' is not of type 'integer')"]
    assert "problems_omitted" not in s.details
