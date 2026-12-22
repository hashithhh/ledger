"""ACCEPTANCE TESTS for idempotent, bounded POST /v1/traces (vault item 1.4, owner-owned).

The owner rewrites src/ledger/api/ingest.py until these pass. Provisional semantics
(docs/adr/009-ingest-idempotency-and-bounds.md):
- first POST                     -> 201, body {trace_id, turn_ids, turn_count}
- same payload again             -> 201, byte-identical body, header Idempotent-Replay: true, no new rows
- same trace_id, other payload   -> 409 trace_conflict, nothing changed
- malformed                      -> 422 ; bad/missing/revoked key -> 401 ; body too large -> 413
"""

import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import psycopg
import pytest
from conftest import make_client, make_project

from ledger.identity import turn_id


def trace(trace_id="trace-1", n_turns=2, answer="8 minutes."):
    return {
        "trace_id": trace_id,
        "agent": "synthetic-agent",
        "turns": [
            {
                "turn_index": i,
                "input": f"FAKE question {i}?",
                "output": answer,
                "retrieved_context": ["FAKE: the rollback budget is 8 minutes."],
                "tool_calls": [{"name": "search", "arguments": {"q": "rollback"}, "result": "ok"}],
            }
            for i in range(n_turns)
        ],
    }


def counts(db_url):
    with psycopg.connect(db_url) as conn:
        return tuple(conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("traces", "turns"))  # noqa: S608


def auth(key):
    return {"Authorization": f"Bearer {key}"}


def test_first_post_creates_trace_and_turns(api):
    client, key, project, db_url = api
    r = client.post("/v1/traces", json=trace(n_turns=3), headers=auth(key))
    assert r.status_code == 201
    assert r.json() == {
        "trace_id": "trace-1",
        "turn_ids": [turn_id(project, "trace-1", i) for i in range(3)],
        "turn_count": 3,
    }
    assert "Idempotent-Replay" not in r.headers
    assert counts(db_url) == (1, 3)


def test_same_payload_twice_is_one_row_and_identical_response(api):
    client, key, _, db_url = api
    r1 = client.post("/v1/traces", json=trace(), headers=auth(key))
    r2 = client.post("/v1/traces", json=trace(), headers=auth(key))
    assert (r1.status_code, r2.status_code) == (201, 201)
    assert r1.content == r2.content
    assert r2.headers.get("Idempotent-Replay") == "true"
    assert counts(db_url) == (1, 2)


def test_key_order_does_not_break_idempotency(api):
    client, key, _, db_url = api
    body = trace()
    reordered = json.loads(json.dumps(body, sort_keys=True))
    assert client.post("/v1/traces", json=body, headers=auth(key)).status_code == 201
    r = client.post(
        "/v1/traces", content=json.dumps(reordered), headers={**auth(key), "Content-Type": "application/json"}
    )
    assert r.status_code == 201 and r.headers.get("Idempotent-Replay") == "true"
    assert counts(db_url) == (1, 2)


def test_conflicting_payload_for_same_trace_id_is_409_and_changes_nothing(api):
    client, key, _, db_url = api
    assert client.post("/v1/traces", json=trace(answer="8 minutes."), headers=auth(key)).status_code == 201
    r = client.post("/v1/traces", json=trace(answer="9 minutes."), headers=auth(key))
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "trace_conflict"
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT DISTINCT output FROM turns").fetchall() == [("8 minutes.",)]
    assert counts(db_url) == (1, 2)


def test_concurrent_duplicates_create_exactly_one_trace(live_api):
    base_url, key, _, db_url = live_api
    body = trace(n_turns=4)
    with httpx.Client(base_url=base_url, timeout=30) as c, ThreadPoolExecutor(16) as ex:
        responses = list(ex.map(lambda _: c.post("/v1/traces", json=body, headers=auth(key)), range(32)))
    assert {r.status_code for r in responses} == {201}
    assert len({r.content for r in responses}) == 1
    assert sum(r.headers.get("Idempotent-Replay") != "true" for r in responses) == 1
    assert counts(db_url) == (1, 4)


def test_concurrent_conflicting_payloads_one_wins(live_api):
    base_url, key, _, db_url = live_api
    bodies = [trace(answer=f"answer {i}") for i in range(12)]
    with httpx.Client(base_url=base_url, timeout=30) as c, ThreadPoolExecutor(12) as ex:
        responses = list(ex.map(lambda b: c.post("/v1/traces", json=b, headers=auth(key)), bodies))
    codes = sorted(r.status_code for r in responses)
    assert codes.count(201) == 1 and codes.count(409) == 11
    assert counts(db_url) == (1, 2)


@pytest.mark.parametrize(
    "bad",
    [
        {"trace_id": "t", "turns": []},
        {"trace_id": "has space", "turns": [{"turn_index": 0}]},
        {"trace_id": "t", "turns": [{"turn_index": 0}], "project": "other"},
        {"turns": [{"turn_index": 0}]},
    ],
)
def test_malformed_is_422_and_writes_nothing(api, bad):
    client, key, _, db_url = api
    assert client.post("/v1/traces", json=bad, headers=auth(key)).status_code == 422
    assert counts(db_url) == (0, 0)


def test_invalid_json_is_422(api):
    client, key, _, _ = api
    r = client.post(
        "/v1/traces", content=b"{not json", headers={**auth(key), "Content-Type": "application/json"}
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer ldg_nope_nope"}, {"Authorization": "Basic x"}]
)
def test_missing_or_bad_key_is_401(api, headers):
    client, _, _, db_url = api
    assert client.post("/v1/traces", json=trace(), headers=headers).status_code == 401
    assert counts(db_url) == (0, 0)


def test_revoked_key_is_401(api):
    client, key, _, db_url = api
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE api_keys SET revoked_at = now()")
    assert client.post("/v1/traces", json=trace(), headers=auth(key)).status_code == 401


def test_body_over_limit_is_413_and_writes_nothing(api_small_body):
    client, key, _, db_url = api_small_body
    r = client.post("/v1/traces", json=trace(n_turns=50), headers=auth(key))
    assert r.status_code == 413
    assert counts(db_url) == (0, 0)


def test_projects_are_isolated(api):
    client, key_a, project_a, db_url = api
    _, key_b = make_project(db_url, "other-project", store_content=True)
    ra = client.post("/v1/traces", json=trace(), headers=auth(key_a))
    rb = client.post("/v1/traces", json=trace(), headers=auth(key_b))
    assert (ra.status_code, rb.status_code) == (201, 201)
    assert set(ra.json()["turn_ids"]).isdisjoint(rb.json()["turn_ids"])
    assert counts(db_url) == (2, 4)


def jobs_count(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute("SELECT count(*) FROM jobs").fetchone()[0]


def test_ingest_enqueues_one_job_per_turn_per_scorer(db_url):
    _, key = make_project(db_url, "demo", store_content=True)
    with make_client(db_url, scorers=("task_completion", "path_efficiency")) as client:
        assert client.post("/v1/traces", json=trace(n_turns=3), headers=auth(key)).status_code == 201
        assert jobs_count(db_url) == 6
        client.post("/v1/traces", json=trace(n_turns=3), headers=auth(key))  # replay
        assert jobs_count(db_url) == 6


def test_saturated_is_429_counts_the_reject_and_writes_nothing(db_url):
    """Bounded ingest (docs/adr/010): at max_pending_jobs queued+running, new traces are refused."""
    _, key = make_project(db_url, "demo", store_content=True)
    with make_client(db_url, scorers=("task_completion",), max_pending_jobs=2) as client:
        assert client.post("/v1/traces", json=trace("t1", n_turns=2), headers=auth(key)).status_code == 201
        before = counts(db_url)
        r = client.post("/v1/traces", json=trace("t2", n_turns=1), headers=auth(key))
        assert r.status_code == 429 and "Retry-After" in r.headers
        assert counts(db_url) == before and jobs_count(db_url) == 2
        client.post("/v1/traces", json=trace("t3", n_turns=1), headers=auth(key))
        stats = client.get("/v1/stats", headers=auth(key)).json()
        assert stats["ingest_rejected_saturated"] == 2
        assert stats["jobs"]["queued"] == 2


def test_replay_is_still_answered_when_saturated(db_url):
    _, key = make_project(db_url, "demo", store_content=True)
    with make_client(db_url, scorers=("task_completion",), max_pending_jobs=2) as client:
        first = client.post("/v1/traces", json=trace("t1", n_turns=2), headers=auth(key))
        again = client.post("/v1/traces", json=trace("t1", n_turns=2), headers=auth(key))
        assert again.status_code == 201 and again.content == first.content
        assert again.headers.get("Idempotent-Replay") == "true"


def test_stats_requires_a_key(api):
    client, _, _, _ = api
    assert client.get("/v1/stats").status_code == 401


def test_metadata_only_project_stores_no_content(api):
    client, _, _, db_url = api
    _, key = make_project(db_url, "meta-only", store_content=False)
    assert client.post("/v1/traces", json=trace(), headers=auth(key)).status_code == 201
    with psycopg.connect(db_url) as conn:
        row = conn.execute(
            "SELECT content_stored, input, output, retrieved_context, tool_calls, tool_calls_meta "
            "FROM turns t JOIN projects p ON p.id = t.project_id "
            "WHERE p.name = 'meta-only' AND turn_index = 0"
        ).fetchone()
    assert row[:5] == (False, None, None, None, None)
    assert row[5] == [{"name": "search", "error": False, "duration_ms": None, "repeat_of": None}]
