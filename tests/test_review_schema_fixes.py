"""DRAFT (Claude, branch draft/owner-fixes, 2026-10-02) - owner must review and adopt.

Pins the schema fixes for findings S1-S4 (docs/review/c-review-findings.md). New file: the frozen tests and
the earlier review tests are not edited. API tests use a client that returns 500s instead of raising, so a
crash is visible as a status code.
"""

import json
import math

import psycopg
import pytest
from conftest import _app, make_project
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ledger.schema import MAX_EXPECTED_MIN_STEPS, PG_INT4_MAX, TracePayload

NUL, SURROGATE = "x\u0000y", "x\ud800y"


@pytest.fixture
def raw(db_url):
    """(client that never raises server errors, auth headers, db_url)."""
    _, key = make_project(db_url, "fixes", store_content=True)
    with TestClient(_app(db_url), raise_server_exceptions=False) as client:
        yield client, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, db_url


def _payload(trace_id="fix-1", **turn):
    base = {"turn_index": 0, "input": "FAKE q", "output": "FAKE a"}
    base.update(turn)
    return {"trace_id": trace_id, "turns": [base]}


def _count(db_url, table):
    with psycopg.connect(db_url) as conn:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608 - fixed table names


def _post(client, headers, body: dict):
    # json.dumps escapes a lone surrogate as \ud800 and writes NaN/Infinity tokens, as a lenient client would.
    return client.post("/v1/traces", content=json.dumps(body).encode("ascii"), headers=headers)


# Every free-form location the walker must cover, as (description, function that plants `bad` there).
LOCATIONS = {
    "trace agent": lambda bad: {**_payload(), "agent": bad},
    "trace metadata value": lambda bad: {**_payload(), "metadata": {"k": bad}},
    "trace metadata key": lambda bad: {**_payload(), "metadata": {bad: 1}},
    "input": lambda bad: _payload(input=bad),
    "output": lambda bad: _payload(output=bad),
    "retrieved_context item": lambda bad: _payload(retrieved_context=["ok", bad]),
    "model": lambda bad: _payload(model=bad),
    "turn metadata nested value": lambda bad: _payload(metadata={"a": [{"b": bad}]}),
    "turn metadata nested key": lambda bad: _payload(metadata={"a": {bad: 1}}),
    "tool name": lambda bad: _payload(tool_calls=[{"name": bad}]),
    "tool argument value": lambda bad: _payload(tool_calls=[{"name": "s", "arguments": {"q": bad}}]),
    "tool argument key": lambda bad: _payload(tool_calls=[{"name": "s", "arguments": {bad: "q"}}]),
    "tool result": lambda bad: _payload(tool_calls=[{"name": "s", "result": {"r": [bad]}}]),
    "tool error": lambda bad: _payload(tool_calls=[{"name": "s", "error": bad}]),
    "tool-spec name": lambda bad: _payload(tools=[{"name": bad}]),
    "tool-spec parameters": lambda bad: _payload(
        tools=[{"name": "s", "parameters": {"properties": {bad: {}}}}]
    ),
}
STRING_ONLY = {"trace agent", "input", "output", "retrieved_context item", "model", "tool name", "tool error",
               "tool-spec name"}  # fmt: skip
KEY_LOCATIONS = {
    "trace metadata key", "turn metadata nested key", "tool argument key", "tool-spec parameters"
}  # fmt: skip


# Pins S2: a lone surrogate anywhere (values and dict keys) is a 422 and writes nothing, never a 500.
@pytest.mark.parametrize("where", list(LOCATIONS))
def test_lone_surrogate_is_422_not_500(raw, where):
    client, h, db_url = raw
    r = _post(client, h, LOCATIONS[where](SURROGATE))
    assert r.status_code == 422, (where, r.status_code, r.text[:300])
    assert _count(db_url, "traces") == 0


# Pins S2: U+0000 anywhere (values and dict keys) is a 422 and writes nothing, never a 500.
@pytest.mark.parametrize("where", list(LOCATIONS))
def test_nul_is_422_not_500(raw, where):
    client, h, db_url = raw
    r = _post(client, h, LOCATIONS[where](NUL))
    assert r.status_code == 422, (where, r.status_code, r.text[:300])
    assert _count(db_url, "traces") == 0


# Pins S2 (the case named in the run-5 prompt): NUL in a dict KEY is a 422.
@pytest.mark.parametrize("where", sorted(KEY_LOCATIONS))
def test_nul_in_a_dict_key_is_422(raw, where):
    client, h, db_url = raw
    assert _post(client, h, LOCATIONS[where](NUL)).status_code == 422
    assert _count(db_url, "traces") == 0


# Pins S3: NaN, Infinity and -Infinity in any free-form JSON location are a 422, not stored as null.
@pytest.mark.parametrize("number", [math.nan, math.inf, -math.inf], ids=["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("where", [w for w in LOCATIONS if w not in STRING_ONLY and w not in KEY_LOCATIONS])
def test_non_finite_number_is_422(raw, where, number):
    client, h, db_url = raw
    r = _post(client, h, LOCATIONS[where](number))
    assert r.status_code == 422, (where, r.status_code, r.text[:300])
    assert _count(db_url, "traces") == 0


# Pins S3: canonical_sha256 raises instead of coercing a non-finite number to null (a model that skipped
# validation, or was mutated after it).
@pytest.mark.parametrize("number", [math.nan, math.inf, -math.inf])
def test_fingerprint_raises_on_non_finite_number(number):
    p = TracePayload.model_validate(_payload(metadata={"k": 1.0}))
    p.turns[0].metadata["k"] = number
    with pytest.raises(ValueError, match="non-finite"):
        p.canonical_sha256()


# Pins S4: duration_ms rejects +inf, -inf, NaN and negatives; accepts 0, a large finite value and None.
@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan, -1.0, "inf", "Infinity"])
def test_duration_must_be_finite_and_non_negative(value):
    with pytest.raises(ValidationError):
        TracePayload.model_validate(_payload(tool_calls=[{"name": "s", "duration_ms": value}]))


@pytest.mark.parametrize("value", [0, 0.0, 1e308, None])
def test_duration_accepts_finite_non_negative(value):
    TracePayload.model_validate(_payload(tool_calls=[{"name": "s", "duration_ms": value}]))


# Pins S1: the bounds are inclusive at the column limit / product cap and 422 one above, end to end.
@pytest.mark.parametrize(
    ("field", "ok", "too_big"),
    [("turn_index", PG_INT4_MAX, PG_INT4_MAX + 1), ("expected_min_steps", MAX_EXPECTED_MIN_STEPS,
                                                     MAX_EXPECTED_MIN_STEPS + 1)],
)  # fmt: skip
def test_integer_bounds_end_to_end(raw, field, ok, too_big):
    client, h, db_url = raw
    assert _post(client, h, _payload("big-no", **{field: too_big})).status_code == 422
    assert _count(db_url, "traces") == 0
    r = _post(client, h, _payload("big-ok", **{field: ok}))
    assert r.status_code == 201, r.text[:300]
    assert _count(db_url, "turns") == 1


# Pins faithful capture: 1 and 1.0 are different payloads, so different fingerprints (a client that
# re-serialises 1 as 1.0 gets a 409 on replay; that is the documented cost).
def test_int_and_float_give_different_fingerprints():
    a = TracePayload.model_validate(_payload(tool_calls=[{"name": "s", "arguments": {"n": 1}}]))
    b = TracePayload.model_validate(_payload(tool_calls=[{"name": "s", "arguments": {"n": 1.0}}]))
    assert a.canonical_sha256() != b.canonical_sha256()


# Pins replay stability: explicit defaults and omitted fields give the same fingerprint.
def test_explicit_defaults_and_omitted_fields_give_the_same_fingerprint():
    a = TracePayload.model_validate({"trace_id": "d", "turns": [{"turn_index": 0}]})
    b = TracePayload.model_validate({
        "trace_id": "d", "agent": None, "metadata": {},
        "turns": [{"turn_index": 0, "input": None, "output": None, "retrieved_context": [], "tool_calls": [],
                   "tools": [], "model": None, "expected_min_steps": None, "metadata": {}}],
    })  # fmt: skip
    assert a.canonical_sha256() == b.canonical_sha256()


# Pins: the fixes change no fingerprint of a valid payload. Golden values computed on main (e9308cc) before
# the change; every stored trace's replay still matches.
GOLDEN = {
    "89c1d11504d5b1821ad1d085c600da4c52623d1375abb45f4cd60958ad5c4c08": {
        "trace_id": "g-1", "turns": [{"turn_index": 0}]},
    "badf6c9d592d6951b3948c1ce4f442394f3cfe3dfdda645abd96f776c4889c97": {
        "trace_id": "g-2", "agent": "bot",
        "metadata": {"b": [1, 2.5, None, True], "a": {"z": "é漢🙂", "y": -0.0}},
        "turns": [{"turn_index": 1, "input": "q", "output": "a", "retrieved_context": ["c1", "c2"],
                   "model": "m", "expected_min_steps": 2, "metadata": {"k": 1e300},
                   "tool_calls": [{"name": "s", "arguments": {"n": 1, "f": 1.0, "s": "x"},
                                   "result": {"r": [1]}, "error": None, "duration_ms": 12.5}],
                   "tools": [{"name": "s", "parameters": {"type": "object"}}]},
                  {"turn_index": 0, "input": "q0"}],
    },
}  # fmt: skip


@pytest.mark.parametrize("digest", list(GOLDEN))
def test_valid_payload_fingerprints_unchanged(digest):
    assert TracePayload.model_validate(GOLDEN[digest]).canonical_sha256().hex() == digest


# Pins: SQL-looking text in every string field is stored verbatim (parameterised SQL), tables intact.
def test_sql_like_text_is_stored_verbatim(raw):
    client, h, db_url = raw
    evil = "x'); DROP TABLE traces; --"
    body = {"trace_id": "fix-sql", "agent": evil, "metadata": {evil: evil},
            "turns": [{"turn_index": 0, "input": evil, "output": evil, "retrieved_context": [evil],
                       "model": evil, "metadata": {"k": evil},
                       "tool_calls": [{"name": evil, "arguments": {evil: evil}, "result": evil,
                                       "error": evil}],
                       "tools": [{"name": evil, "parameters": {"type": "object"}}]}]}  # fmt: skip
    assert _post(client, h, body).status_code == 201
    with psycopg.connect(db_url) as conn:
        row = conn.execute(
            "SELECT t.agent, t.metadata, u.input, u.output, u.retrieved_context, u.agent_model, u.tool_calls "
            "FROM traces t JOIN turns u ON u.trace_id = t.trace_id WHERE t.trace_id = 'fix-sql'"
        ).fetchone()
    agent, meta, input_, output, ctx, model, calls = row
    assert agent == input_ == output == model == evil
    assert meta == {evil: evil} and ctx == [evil]
    assert calls[0]["name"] == calls[0]["result"] == calls[0]["error"] == evil
    assert calls[0]["arguments"] == {evil: evil}
    assert _count(db_url, "traces") == 1


# Pins: a 422 caused by an unrenderable value still has FastAPI's error shape (detail list with type/loc/msg).
def test_422_body_keeps_the_error_shape(raw):
    client, h, _ = raw
    r = _post(client, h, _payload(metadata={"k": math.nan}))
    assert r.status_code == 422
    (err,) = r.json()["detail"]
    assert err["type"] == "value_error" and "non-finite" in err["msg"] and err["loc"] == ["body"]


# Pins: a 5000-digit integer (over Python's 4300-digit int conversion limit) inside free-form JSON is a client
# error (422 or 400) and writes nothing, never a 500. Added at the owner's request (run 5, after Task 3).
@pytest.mark.parametrize("where", ["metadata", "arguments"])
def test_5000_digit_integer_is_a_client_error_not_500(raw, where):
    client, h, db_url = raw
    big = "9" * 5000  # json.dumps cannot write this int either, so the body is built as text
    turn = (
        f'"metadata": {{"n": {big}}}'
        if where == "metadata"
        else f'"tool_calls": [{{"name": "s", "arguments": {{"n": {big}}}}}]'
    )
    body = f'{{"trace_id": "fix-big", "turns": [{{"turn_index": 0, {turn}}}]}}'
    r = client.post("/v1/traces", content=body.encode("ascii"), headers=h)
    print(f"5000-digit integer in {where}: HTTP {r.status_code} {r.text[:200]}")
    assert r.status_code in (400, 422), (r.status_code, r.text[:300])
    assert _count(db_url, "traces") == 0


# Pins ADR-009 option B (2026-11-26): the order of the turns list is not part of a trace's identity, so a
# client that resends the same turns in another order gets a replay, not a 409.
def test_reorder_turns_give_the_same_fingerprint():
    turns = [{"turn_index": 0, "input": "q0"}, {"turn_index": 1, "input": "q1"}]
    a = TracePayload.model_validate({"trace_id": "r", "turns": turns})
    b = TracePayload.model_validate({"trace_id": "r", "turns": list(reversed(turns))})
    assert a.canonical_sha256() == b.canonical_sha256()
