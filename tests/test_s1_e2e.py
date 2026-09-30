"""S1 end to end (vault 'first end-to-end slice'), against real Postgres with a FAKE judge:

one turn ingested via POST /v1/traces -> persisted -> claimed by a worker (SKIP LOCKED) ->
scored by task completion (canonical prompt) with a rationale -> readable at GET /v1/turns/{id}.
"""

from conftest import make_client, make_project
from fake_judge import FakeJudge

from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once

JUDGE = dict(judge_base_url="http://fake-judge/v1", judge_model="fake-judge-model", judge_temperature="0.3")


def drain(db_url: str, settings: Settings, judge: FakeJudge) -> int:
    handler = build_handler(settings, judge_transport=judge.transport())
    pool = make_pool(settings)
    pool.open(wait=True)
    processed = 0
    try:
        while run_once(pool, handler, worker_id="e2e-worker", settings=settings):
            processed += 1
    finally:
        pool.close()
    return processed


def test_s1_slice_end_to_end(db_url):
    _, key = make_project(db_url, "demo", store_content=True)
    headers = {"Authorization": f"Bearer {key}"}
    trace = {
        "trace_id": "s1-trace",
        "agent": "synthetic-agent",
        "turns": [
            {
                "turn_index": 0,
                "input": "FAKE: what is the rollback budget?",
                "output": "FAKE_SCORE=0.3 It is 8 minutes.",
                "retrieved_context": ["FAKE: the rollback budget is 8 minutes."],
            }
        ],
    }
    settings = Settings(database_url=db_url, scorers=("task_completion",), **JUDGE)
    with make_client(db_url, scorers=("task_completion",)) as client:
        r = client.post("/v1/traces", json=trace, headers=headers)
        assert r.status_code == 201
        (tid,) = r.json()["turn_ids"]

        before = client.get(f"/v1/turns/{tid}", headers=headers).json()
        assert before["scores"] == [] and before["jobs"][0]["state"] == "queued"

        judge = FakeJudge()
        assert drain(db_url, settings, judge) == 1
        assert judge.calls == 1
        assert "FAKE: what is the rollback budget?" in judge.bodies[0]["messages"][0]["content"]

        turn = client.get(f"/v1/turns/{tid}", headers=headers).json()
    assert turn["turn_id"] == tid and turn["trace_id"] == "s1-trace"
    (score,) = turn["scores"]
    assert score["scorer"] == "task_completion"
    # the first score of this scorer in the project: the cold-start guard flags it (ADR-015), value untouched
    assert score["value"] == 0.3 and score["low_confidence"] is True
    assert score["rationale"].startswith("FAKE rationale") and "Cold start" in score["rationale"]
    assert score["details"]["cold_start"] == {"prior_scores": 0, "min_samples": 30}
    assert score["scorer_version"].startswith("llm-task_completion/v1/prompt-")
    assert turn["jobs"] == [{"scorer": "task_completion", "state": "done", "attempts": 1, "last_error": None}]


def test_worker_rerun_does_not_double_score(db_url):
    _, key = make_project(db_url, "demo", store_content=True)
    headers = {"Authorization": f"Bearer {key}"}
    body = {"trace_id": "t", "turns": [{"turn_index": 0, "input": "q", "output": "FAKE_SCORE=0.8 a"}]}
    settings = Settings(database_url=db_url, scorers=("task_completion",), **JUDGE)
    with make_client(db_url, scorers=("task_completion",)) as client:
        tid = client.post("/v1/traces", json=body, headers=headers).json()["turn_ids"][0]
        drain(db_url, settings, FakeJudge())
        assert drain(db_url, settings, FakeJudge()) == 0  # nothing left to claim
        assert len(client.get(f"/v1/turns/{tid}", headers=headers).json()["scores"]) == 1
