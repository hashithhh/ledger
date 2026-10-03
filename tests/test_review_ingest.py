"""REVIEW tests for api/ingest.py (OWNER-REWRITE draft) and the auth it depends on
(auth.py, not an owner module).

Added 2026-10-01 (overnight run 3, chunk C). A failing test is a FINDING; owner modules are not changed.
Tests marked `slow` use real sockets and threads.
"""

import hashlib
import threading

import httpx
import psycopg
import pytest
from conftest import _app, live_server, make_project
from fastapi.testclient import TestClient

N_THREADS = 16


def _body(trace_id="dup", turns=2):
    rows = [{"turn_index": i, "input": f"FAKE q{i}", "output": f"FAKE a{i}"} for i in range(turns)]
    return {"trace_id": trace_id, "turns": rows}


def _rows(db_url, sql, args=()):
    with psycopg.connect(db_url) as conn:
        return conn.execute(sql, args).fetchall()


def _hammer(base_url, key, bodies):
    out = [None] * len(bodies)
    barrier = threading.Barrier(len(bodies))

    def go(i):
        with httpx.Client(timeout=30) as c:
            barrier.wait()
            r = c.post(f"{base_url}/v1/traces", json=bodies[i], headers={"Authorization": f"Bearer {key}"})
            is_json = r.headers.get("content-type", "").startswith("application/json")
            out[i] = (r.status_code, r.json() if is_json else r.text, r.headers.get("Idempotent-Replay"))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(len(bodies))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return out


# Pins: N concurrent identical POSTs -> one trace, one set of turns and jobs, identical 201 bodies,
# exactly one non-replay response.
@pytest.mark.slow
def test_concurrent_identical_posts_are_one_trace_with_identical_responses(db_url):
    _, key = make_project(db_url, "review", store_content=True)
    with live_server(_app(db_url, pool_max=N_THREADS + 2, scorers=("path_efficiency",))) as base_url:
        results = _hammer(base_url, key, [_body()] * N_THREADS)
    assert {s for s, _, _ in results} == {201}, results
    assert len({repr(b) for _, b, _ in results}) == 1
    assert sum(1 for _, _, replay in results if replay != "true") == 1
    assert _rows(db_url, "SELECT count(*) FROM traces")[0][0] == 1
    assert _rows(db_url, "SELECT count(*) FROM turns")[0][0] == 2
    assert _rows(db_url, "SELECT count(*) FROM jobs")[0][0] == 2


# Pins: under saturation, every 429 increments the counter exactly once (counter == number of 429s), and a
# 429 writes nothing.
@pytest.mark.slow
def test_saturation_counter_matches_the_429s_under_concurrency(db_url):
    _, key = make_project(db_url, "review", store_content=True)
    app = _app(db_url, pool_max=N_THREADS + 2, scorers=("path_efficiency",), max_pending_jobs=4)
    with live_server(app) as base_url:
        results = _hammer(base_url, key, [_body(f"sat-{i}") for i in range(N_THREADS)])
    statuses = [s for s, _, _ in results]
    assert set(statuses) <= {201, 429}, statuses
    rejected = statuses.count(429)
    counter = _rows(
        db_url, "SELECT coalesce(max(value), 0) FROM counters WHERE name = 'ingest_rejected_saturated'"
    )
    assert counter[0][0] == rejected
    assert _rows(db_url, "SELECT count(*) FROM traces")[0][0] == statuses.count(201)


@pytest.fixture
def raw(db_url):
    _, key = make_project(db_url, "review", store_content=True)
    with TestClient(_app(db_url, max_body_bytes=4000), raise_server_exceptions=False) as client:
        yield client, key, db_url


# Pins: the key is stored only as SHA-256; the plaintext appears nowhere in api_keys.
def test_key_is_stored_hashed_only(raw):
    _, key, db_url = raw
    (row,) = _rows(db_url, "SELECT key_prefix, key_hash::text, label FROM api_keys")
    assert key not in " ".join(str(c) for c in row)
    (stored,) = _rows(db_url, "SELECT key_hash FROM api_keys")[0]
    assert bytes(stored) == hashlib.sha256(key.encode()).digest()


# Pins: malformed or altered credentials are 401 and write nothing.
MANGLES = [
    lambda k: k + "\n",
    lambda k: k.upper(),
    lambda k: " " + k,
    lambda k: k[:-1] + ("0" if k[-1] != "0" else "1"),
    lambda k: k.replace("ldg_", "LDG_"),
    lambda k: "",
    lambda k: "ldg_00000000_" + "0" * 64,
]


@pytest.mark.parametrize("mangle", MANGLES)
def test_mangled_keys_are_401(raw, mangle):
    client, key, db_url = raw
    r = client.post("/v1/traces", json=_body("auth"), headers={"Authorization": f"Bearer {mangle(key)}"})
    assert r.status_code == 401, (r.status_code, r.text[:200])
    assert _rows(db_url, "SELECT count(*) FROM traces")[0][0] == 0


# Pins: other auth schemes and a missing header are 401.
# DRAFT (Claude, draft/owner-fixes, I1): "bearer {k}" moved out of this list. RFC 9110 section 11.1 makes the
# auth scheme case-insensitive, so a lowercase scheme with a valid key is accepted (next test).
@pytest.mark.parametrize("header", [None, "Basic abc", "Bearer", "Token {k}"])
def test_wrong_scheme_is_401(raw, header):
    client, key, _ = raw
    headers = {} if header is None else {"Authorization": header.format(k=key)}
    assert client.post("/v1/traces", json=_body("auth2"), headers=headers).status_code == 401


# Pins: the scheme is case-insensitive (RFC 9110 section 11.1); the key itself is still matched exactly.
def test_lowercase_scheme_is_accepted(raw):
    client, key, _ = raw
    r = client.post("/v1/traces", json=_body("auth3"), headers={"Authorization": f"bearer {key}"})
    assert r.status_code == 201, (r.status_code, r.text[:200])


# Pins: a body over the limit is 413 and writes nothing; a body just under it is accepted.
def test_body_limit_boundary(raw):
    client, key, db_url = raw
    h = {"Authorization": f"Bearer {key}"}
    big = _body("big")
    big["turns"][0]["input"] = "x" * 5000
    assert client.post("/v1/traces", json=big, headers=h).status_code == 413
    assert _rows(db_url, "SELECT count(*) FROM traces")[0][0] == 0
    ok = _body("ok")
    ok["turns"][0]["input"] = "x" * 2000
    assert client.post("/v1/traces", json=ok, headers=h).status_code == 201


# Pins: malformed bodies are 422 (not 500) and write nothing.
MALFORMED = [
    b"{",
    b"[]",
    b'{"trace_id": "x"}',
    b'{"trace_id": "x", "turns": "no"}',
    b'{"trace_id": "x", "turns": [{"turn_index": -1}]}',
    b"\xff\xfe",
]


@pytest.mark.parametrize("content", MALFORMED)
def test_malformed_bodies_are_422(raw, content):
    client, key, db_url = raw
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    r = client.post("/v1/traces", content=content, headers=h)
    assert r.status_code == 422, (r.status_code, r.text[:200])
    assert _rows(db_url, "SELECT count(*) FROM traces")[0][0] == 0


# Pins: a conflicting replay is 409 and changes nothing, also when the first write's turns differ in count.
def test_conflicting_payload_with_different_turn_count_is_409(raw):
    client, key, db_url = raw
    h = {"Authorization": f"Bearer {key}"}
    assert client.post("/v1/traces", json=_body("c", 2), headers=h).status_code == 201
    assert client.post("/v1/traces", json=_body("c", 3), headers=h).status_code == 409
    assert _rows(db_url, "SELECT count(*) FROM turns")[0][0] == 2
