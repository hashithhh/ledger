"""ACCEPTANCE TESTS for the Ledger trace schema (vault item 1.2, owner-owned).

The payload a client POSTs to /v1/traces. The project is never part of the payload: it
comes from the API key (security boundary: never client-supplied).
"""

import pytest
from pydantic import ValidationError

from ledger.schema import MAX_TURNS_PER_TRACE, TracePayload


def turn(i=0, **over):
    t = {
        "turn_index": i,
        "input": "What is the rollback budget?",
        "output": "8 minutes.",
        "retrieved_context": ["The rollback budget is 8 minutes."],
        "tool_calls": [{"name": "search", "arguments": {"q": "rollback"}, "result": "ok", "error": None}],
    }
    t.update(over)
    return t


def payload(**over):
    p = {"trace_id": "trace-1", "agent": "synthetic-agent", "turns": [turn(0)]}
    p.update(over)
    return p


def test_minimal_valid_payload():
    t = TracePayload.model_validate(payload())
    assert t.trace_id == "trace-1" and len(t.turns) == 1
    assert t.turns[0].tool_calls[0].name == "search"


def test_optional_fields_default_sensibly():
    t = TracePayload.model_validate({"trace_id": "t", "turns": [{"turn_index": 0}]})
    tt = t.turns[0]
    assert tt.input is None and tt.output is None
    assert tt.retrieved_context == [] and tt.tool_calls == [] and tt.tools == []
    assert t.metadata == {} and tt.metadata == {}


def test_project_is_never_accepted_from_the_client():
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(project="someone-else"))


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(surprise=1))
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(turns=[turn(0, surprise=1)]))


@pytest.mark.parametrize("tid", ["", " ", "a" * 201, "has space", "semi;colon", "slash/x"])
def test_trace_id_charset_and_length(tid):
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(trace_id=tid))


@pytest.mark.parametrize("tid", ["a", "trace-1", "run_2026.09.30:abc", "A" * 200])
def test_trace_id_valid_forms(tid):
    assert TracePayload.model_validate(payload(trace_id=tid)).trace_id == tid


def test_turns_required_and_bounded():
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(turns=[]))
    too_many = [turn(i) for i in range(MAX_TURNS_PER_TRACE + 1)]
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(turns=too_many))


def test_turn_index_non_negative_and_unique():
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(turns=[turn(-1)]))
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(turns=[turn(0), turn(0)]))


def test_tool_call_requires_a_name():
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(turns=[turn(0, tool_calls=[{"arguments": {}}])]))


def test_declared_tools_carry_a_json_schema():
    t = TracePayload.model_validate(
        payload(turns=[turn(0, tools=[{"name": "search", "parameters": {"type": "object"}}])])
    )
    assert t.turns[0].tools[0].parameters == {"type": "object"}


def test_expected_min_steps_is_optional_positive():
    assert (
        TracePayload.model_validate(payload(turns=[turn(0, expected_min_steps=2)]))
        .turns[0]
        .expected_min_steps
        == 2
    )
    with pytest.raises(ValidationError):
        TracePayload.model_validate(payload(turns=[turn(0, expected_min_steps=0)]))


def test_canonical_hash_is_stable_and_order_insensitive_for_keys():
    a = TracePayload.model_validate(payload(metadata={"x": 1, "y": 2}))
    b = TracePayload.model_validate(payload(metadata={"y": 2, "x": 1}))
    assert a.canonical_sha256() == b.canonical_sha256()
    c = TracePayload.model_validate(payload(metadata={"x": 1, "y": 3}))
    assert a.canonical_sha256() != c.canonical_sha256()
