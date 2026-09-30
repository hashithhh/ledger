"""Case snapshot (vault 3.2): what a reviewer sees, frozen at proposal time.

- inputs, context, tool calls and output (only if the project stores content, ADR-013)
- the failing score with its rationale; the expected-behaviour draft = that rationale (ADR-005)
- promotion needs a non-blank expected behaviour (enforced by Postgres, test_cases_schema.py;
  by the API, test_promotion_api.py)
"""

import psycopg
from conftest import make_client, make_project

from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once

TURN = {
    "turn_index": 0,
    "input": "FAKE: where is order A-1?",
    "output": "FAKE: it shipped",
    "retrieved_context": ["FAKE: orders ship in 2 days"],
    "tool_calls": [{"name": "lookup", "arguments": {"order_id": "A-1"}, "result": "FAKE shipped"}] * 4,
    "tools": [{"name": "lookup", "parameters": {"type": "object"}}],
    "model": "fake-model",
    "expected_min_steps": 1,
    "metadata": {"FAKE": "meta"},
}


def _run(db_url, store_content):
    _, key = make_project(db_url, "demo", store_content=store_content)
    s = Settings(database_url=db_url, scorers=("path_efficiency",), cold_start_min_samples=0)
    with make_client(db_url, scorers=("path_efficiency",)) as client:
        body = {"trace_id": "trace-7", "turns": [TURN]}
        assert (
            client.post("/v1/traces", json=body, headers={"Authorization": f"Bearer {key}"}).status_code
            == 201
        )
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass
    with psycopg.connect(db_url) as conn:
        return conn.execute(
            "SELECT snapshot, expected_behaviour_draft, expected_behaviour FROM cases"
        ).fetchone()


def test_snapshot_holds_everything_a_reviewer_needs(db_url):
    snap, draft, final = _run(db_url, store_content=True)
    assert (snap["trace_id"], snap["turn_index"], snap["content_stored"]) == ("trace-7", 0, True)
    assert (snap["input"], snap["output"]) == (TURN["input"], TURN["output"])
    assert snap["retrieved_context"] == TURN["retrieved_context"]
    assert [c["name"] for c in snap["tool_calls"]] == ["lookup"] * 4
    assert snap["tool_calls"][0]["arguments"] == {"order_id": "A-1"}
    assert snap["tools_declared"] == TURN["tools"] and snap["model"] == "fake-model"
    assert snap["expected_min_steps"] == 1 and snap["metadata"] == {"FAKE": "meta"}
    score = snap["score"]
    assert (score["scorer"], score["value"], score["low_confidence"]) == ("path_efficiency", 0.25, False)
    assert score["scorer_version"] == "prog-path_efficiency/v1" and score["rationale"] == draft


def test_the_draft_is_the_failure_rationale_and_the_final_text_starts_empty(db_url):
    _, draft, final = _run(db_url, store_content=True)
    assert draft == "4 tool calls against an expected minimum of 1." and final is None


def test_metadata_only_snapshot_carries_no_content(db_url):
    snap, _, _ = _run(db_url, store_content=False)
    assert snap["content_stored"] is False
    for field in ("input", "output", "retrieved_context", "tool_calls"):
        assert field not in snap
    assert [c["name"] for c in snap["tool_calls_meta"]] == ["lookup"] * 4
    assert "FAKE: where is order A-1?" not in str(snap) and "order_id" not in str(snap)
