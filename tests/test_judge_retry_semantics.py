"""DRAFT (Claude, branch draft/owner-fixes, 2026-10-04, run 7 Task 3) - owner must review and adopt.

Judge-origin problems must stay RETRYABLE (a judge may answer well next time), while a programmatic
scorer's invalid Score dies after one call (InvalidScore is a NotScorable). Driven end to end: a scripted fake
judge served over real HTTP, the production handler (scoring.build_handler), worker.run_once and queue.py
on Postgres.
"""

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg
import pytest

from ledger.config import Settings
from ledger.db import make_pool
from ledger.queue import enqueue
from ledger.scorers.base import Score
from ledger.scoring import build_handler
from ledger.worker import run_once

BIG = "1" + "0" * 5000  # a 5001-digit integer, past Python's 4300-digit int parsing limit


def judgement(score="0.8", rationale="FAKE ok"):
    return f'{{"score": {score}, "rationale": {json.dumps(rationale)}, "low_confidence": false}}'


def envelope(content, usage='{"total_tokens": 10}', model='"fake-judge"'):
    """Raw response bytes, so non-JSON tokens (NaN, huge ints) can be served exactly as a judge might."""
    choice = f'{{"message": {{"content": {json.dumps(content)}}}, "finish_reason": "stop"}}'
    return f'{{"choices": [{choice}], "model": {model}, "usage": {usage}}}'.encode()


VALID = envelope(judgement())
REPLIES = {
    "out-of-range score": envelope(judgement(score="1.5")),
    "unstorable details (usage NaN)": envelope(judgement(), usage='{"total_tokens": NaN}'),
    "unstorable details (model has NUL)": envelope(judgement(), model='"fake\\u0000judge"'),
    "5000-digit number in the judgement": envelope(judgement(score=BIG)),
    "5000-digit number in the envelope": envelope(judgement(), usage='{"total_tokens": ' + BIG + "}"),
    "NUL in the rationale": envelope(judgement(rationale="FAKE\x00rationale")),
}


class ScriptedJudge:
    """Serves the given replies in order (the last one repeats); counts calls."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0
        judge = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server API
                self.rfile.read(int(self.headers.get("content-length", 0)))
                body = judge.replies[min(judge.calls, len(judge.replies) - 1)]
                judge.calls += 1
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def seed_turn(db_url, scorer="task_completion", max_attempts=3):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name, store_content) VALUES ('judge-retry', true) "
            "ON CONFLICT (name) DO UPDATE SET name = 'judge-retry' RETURNING id"
        ).fetchone()[0]
        tid = f"trace-{uuid.uuid4().hex}"
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, %s, %s, 1)",
            (pid, tid, b"\x00" * 32),
        )
        turn = uuid.uuid4().hex * 2
        conn.execute(
            "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, input, output, "
            "retrieved_context, tool_calls, tool_calls_meta) "
            "VALUES (%s, %s, %s, 0, true, 'FAKE q', 'FAKE a', '[]'::jsonb, '[]'::jsonb, '[]'::jsonb)",
            (turn, pid, tid),
        )
        enqueue(conn, [turn], [scorer], max_attempts=max_attempts)
    return turn


def run_scenario(db_url, replies, max_attempts=3):
    """Drain one task_completion job through the production path. Returns the observed outcome."""
    seed_turn(db_url, max_attempts=max_attempts)
    with ScriptedJudge(replies) as judge:
        s = Settings(database_url=db_url, scorers=("task_completion",), judge_base_url=judge.url,
                     judge_model="fake-judge", judge_temperature="0.3", retry_backoff_s=0,
                     visibility_timeout_s=300, cold_start_min_samples=0)  # fmt: skip
        handler = build_handler(s)
        with make_pool(s) as pool:
            pool.wait()
            for _ in range(10):
                if not run_once(pool, handler, "judge-retry", s):
                    break
        calls = judge.calls
    with psycopg.connect(db_url) as conn:
        state, attempts, last_error = conn.execute("SELECT state, attempts, last_error FROM jobs").fetchone()
        scores = conn.execute("SELECT count(*) FROM scores").fetchone()[0]
        parse = conn.execute("SELECT details->>'parse_attempts' FROM scores").fetchone()
    return {"judge_calls": calls, "state": state, "attempts": attempts, "scores": scores,
            "parse_attempts": parse[0] if parse else None,
            "last_error": (last_error or "")[:120]}  # fmt: skip


# A problem inside the judgement itself is a parse failure: one same-prompt retry inside the attempt.
@pytest.mark.parametrize(
    "kind", ["out-of-range score", "5000-digit number in the judgement", "NUL in the rationale"]
)
def test_bad_judgement_once_then_valid_succeeds_on_the_in_attempt_retry(db_url, kind):
    got = run_scenario(db_url, [REPLIES[kind], VALID])
    assert got | {"last_error": ""} == {"judge_calls": 2, "state": "done", "attempts": 1, "scores": 1,
                                         "parse_attempts": "2", "last_error": ""}, got  # fmt: skip


# A problem in the reply's metadata (stored in details) is a retryable job failure: attempt 2 succeeds.
@pytest.mark.parametrize(
    "kind",
    [
        "unstorable details (usage NaN)",
        "unstorable details (model has NUL)",
        "5000-digit number in the envelope",
    ],
)
def test_bad_judge_reply_once_then_valid_succeeds_on_attempt_2(db_url, kind):
    got = run_scenario(db_url, [REPLIES[kind], VALID])
    assert (got["state"], got["attempts"], got["scores"], got["judge_calls"]) == ("done", 2, 1, 2), got


@pytest.mark.parametrize("kind", list(REPLIES))
def test_a_judge_that_is_always_bad_dies_at_the_attempt_cap_not_at_attempt_1(db_url, kind):
    got = run_scenario(db_url, [REPLIES[kind]], max_attempts=3)
    assert (got["state"], got["attempts"], got["scores"]) == ("dead", 3, 0), got
    assert not got["last_error"].startswith("NotScorable"), got


def test_a_programmatic_scorer_with_an_invalid_score_still_dies_at_attempt_1(db_url, monkeypatch):
    from ledger.scorers.programmatic import PathEfficiencyScorer

    calls = []

    def bad(self, turn):
        calls.append(1)
        return Score(0.5, "FAKE", False, {"x": float("nan")})

    monkeypatch.setattr(PathEfficiencyScorer, "score", bad)
    seed_turn(db_url, scorer="path_efficiency", max_attempts=3)
    s = Settings(
        database_url=db_url, scorers=("path_efficiency",), retry_backoff_s=0, visibility_timeout_s=300
    )
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        for _ in range(10):
            if not run_once(pool, handler, "prog", s):
                break
    with psycopg.connect(db_url) as conn:
        state, attempts, last_error = conn.execute("SELECT state, attempts, last_error FROM jobs").fetchone()
    assert (calls, state, attempts) == ([1], "dead", 1) and last_error.startswith("NotScorable: ")
