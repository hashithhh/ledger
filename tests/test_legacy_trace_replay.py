"""Replays of pre-#55 traces originally sent with unsorted turn indexes."""

import hashlib
import json

import psycopg
from test_ingest import auth, counts, trace

from ledger.schema import TracePayload


def test_pre_sort_trace_upgrades_after_an_exact_replay(api):
    client, key, _, db_url = api
    body = trace(n_turns=3)
    body["turns"].reverse()

    def post(data):
        return client.post("/v1/traces", json=data, headers=auth(key))

    first = post(body)
    assert first.status_code == 201
    payload = TracePayload.model_validate(body)
    before = json.dumps(
        payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    with psycopg.connect(db_url) as conn:
        conn.execute(
            "UPDATE traces SET payload_sha256=%s WHERE trace_id=%s",
            (hashlib.sha256(before.encode()).digest(), body["trace_id"]),
        )
    assert post(trace(answer="changed", n_turns=3)).status_code == 409
    replay = post(body)
    assert replay.status_code == 201 and replay.headers["Idempotent-Replay"] == "true"
    assert post(trace(n_turns=3)).content == first.content
    assert counts(db_url) == (1, 3)
