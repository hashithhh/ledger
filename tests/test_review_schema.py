"""REVIEW tests for schema.py (OWNER-REWRITE draft): edge inputs the frozen tests do not cover.

Added 2026-10-01 (overnight run 3, chunk C). Each test names the behaviour it pins. A failing test here is a
FINDING against the current draft, reported in BUILD_STATE.md; the draft itself is not changed.
The API-level tests use a client that returns 500s instead of raising, so a crash is visible as a status code.
"""

import json
import math

import psycopg
import pytest
from conftest import _app, make_project
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ledger.schema import TracePayload


@pytest.fixture
def raw(db_url):
    """(client that never raises server errors, auth headers, db_url)."""
    _, key = make_project(db_url, "review", store_content=True)
    with TestClient(_app(db_url), raise_server_exceptions=False) as client:
        yield client, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, db_url


def _payload(**turn):
    base = {"turn_index": 0, "input": "FAKE q", "output": "FAKE a"}
    base.update(turn)
    return {"trace_id": "review-1", "turns": [base]}


def _count(db_url, table):
    with psycopg.connect(db_url) as conn:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608 - fixed table names


# Pins: an out-of-range integer is a client error (4xx) and writes nothing, never a 500.
@pytest.mark.parametrize("field", ["turn_index", "expected_min_steps"])
def test_integer_beyond_the_database_column_is_rejected_not_500(raw, field):
    client, h, db_url = raw
    r = client.post("/v1/traces", content=json.dumps(_payload(**{field: 2**31})), headers=h)
    assert 400 <= r.status_code < 500, (r.status_code, r.text[:300])
    assert _count(db_url, "traces") == 0


# Pins: a NUL character (which Postgres text/jsonb cannot hold) is a client error, never a 500.
@pytest.mark.parametrize("where", ["input", "output", "metadata_value", "tool_argument"])
def test_nul_character_is_rejected_not_500(raw, where):
    client, h, db_url = raw
    nul = "FAKE\u0000x"
    turn = {
        "input": {"input": nul},
        "output": {"output": nul},
        "metadata_value": {"metadata": {"k": nul}},
        "tool_argument": {"tool_calls": [{"name": "search", "arguments": {"q": nul}}]},
    }[where]
    r = client.post("/v1/traces", content=json.dumps(_payload(**turn)), headers=h)
    assert 400 <= r.status_code < 500, (r.status_code, r.text[:300])
    assert _count(db_url, "traces") == 0


# Pins: NaN / Infinity inside free-form JSON fields is a client error, never a 500 (JSON has no NaN).
@pytest.mark.parametrize("token", ["NaN", "Infinity"])
def test_non_finite_number_in_arguments_is_rejected_not_500(raw, token):
    client, h, db_url = raw
    body = json.dumps(_payload(tool_calls=[{"name": "search", "arguments": {"q": 1}}])).replace(
        '"q": 1', f'"q": {token}'
    )
    r = client.post("/v1/traces", content=body, headers=h)
    assert 400 <= r.status_code < 500, (r.status_code, r.text[:300])
    assert _count(db_url, "traces") == 0


# Pins: a non-finite duration is a validation error.
@pytest.mark.parametrize("value", [math.nan, math.inf, -1.0])
def test_non_finite_or_negative_duration_is_a_validation_error(value):
    with pytest.raises(ValidationError):
        TracePayload.model_validate(_payload(tool_calls=[{"name": "s", "duration_ms": value}]))


# Pins: the fingerprint is sensitive to int vs float in free-form arguments (documented, not a bug by itself:
# a client that re-serialises 1 as 1.0 gets a 409 on replay).
def test_fingerprint_distinguishes_int_and_float_arguments():
    a = TracePayload.model_validate(_payload(tool_calls=[{"name": "s", "arguments": {"n": 1}}]))
    b = TracePayload.model_validate(_payload(tool_calls=[{"name": "s", "arguments": {"n": 1.0}}]))
    assert a.canonical_sha256() != b.canonical_sha256()


# Pins: an explicit default and an omitted field fingerprint the same
# (replays stay idempotent across clients).
def test_fingerprint_equal_for_explicit_defaults():
    a = TracePayload.model_validate(_payload())
    b = TracePayload.model_validate(_payload(retrieved_context=[], tool_calls=[], tools=[], metadata={}))
    assert a.canonical_sha256() == b.canonical_sha256()


# Pins: SQL-looking text in every string field is stored verbatim (parameterised SQL), tables intact.
def test_sql_injection_text_is_stored_verbatim(raw):
    client, h, db_url = raw
    evil = "x'); DROP TABLE traces; --"
    body = {"trace_id": "review-sql", "agent": evil, "metadata": {evil: evil},
            "turns": [{"turn_index": 0, "input": evil, "output": evil, "retrieved_context": [evil],
                       "model": evil, "metadata": {"k": evil},
                       "tool_calls": [{"name": evil[:200], "arguments": {evil: evil}, "result": evil,
                                       "error": evil}],
                       "tools": [{"name": evil[:200], "parameters": {"type": "object"}}]}]}  # fmt: skip
    r = client.post("/v1/traces", content=json.dumps(body), headers=h)
    assert r.status_code == 201, r.text[:300]
    with psycopg.connect(db_url) as conn:
        agent, input_, output = conn.execute(
            "SELECT t.agent, u.input, u.output FROM traces t JOIN turns u ON u.trace_id = t.trace_id "
            "WHERE t.trace_id = 'review-sql'"
        ).fetchone()
    assert agent == input_ == output == evil
    assert _count(db_url, "traces") == 1
