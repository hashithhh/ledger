"""tool_call_correctness on a declared tool whose JSON schema cannot be used (unknown type, unresolvable or
dangling $ref): the scorer still returns a Score, counts that call as not correct, and says why.

Regression for the 2026-10-02 finding from tests/test_review_scorer_base.py: only SchemaError was caught, so
UnknownType and $ref resolution errors escaped the scorer and the job would be retried until dead.
"""

import pytest

from ledger.scorers.base import TurnView
from ledger.scorers.programmatic import ToolCallCorrectnessScorer


def _turn(parameters):
    calls = [{"name": "search", "arguments": {"q": "x"}}]
    return TurnView(
        turn_id="t" * 64, project_id=1, content_stored=True, input="FAKE q", output="FAKE a",
        retrieved_context=[], tool_calls=calls,
        tool_calls_meta=[{"name": "search", "error": False, "duration_ms": None}],
        tools_declared=[{"name": "search", "parameters": parameters}], agent_model=None,
        expected_min_steps=None, metadata={},
    )  # fmt: skip


@pytest.mark.parametrize(
    "parameters",
    [{"type": "no-such-type"}, {"$ref": "https://example.invalid/schema.json"}, {"$ref": "#/$defs/missing"}],
    ids=["unknown type", "unresolvable remote $ref", "dangling local $ref"],
)
def test_unusable_declared_schema_is_scored_not_raised(parameters):
    s = ToolCallCorrectnessScorer().score(_turn(parameters))
    assert s.value == 0.0
    assert "0/1 tool calls were correct" in s.rationale
    assert "declared schema" in s.rationale


def test_valid_schema_still_validates_arguments():
    s = ToolCallCorrectnessScorer().score(_turn({"type": "object", "properties": {"q": {"type": "integer"}}}))
    assert s.value == 0.0 and "arguments invalid" in s.rationale
    s = ToolCallCorrectnessScorer().score(_turn({"type": "object", "properties": {"q": {"type": "string"}}}))
    assert s.value == 1.0
