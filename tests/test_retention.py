"""Content retention and erasure (ADR-025): what goes, what stays, and that nothing brings it back."""

import threading

import psycopg
import pytest
from conftest import app_tables, make_client, make_project
from psycopg import sql
from psycopg.rows import dict_row

from ledger import admin
from ledger.config import Settings
from ledger.db import make_pool
from ledger.retention import ERASED, parse_policy, policy_text, sweep
from ledger.scoring import build_handler
from ledger.worker import METRICS, retention_loop, run_once

SETTINGS = dict(scorers=("path_efficiency",), cold_start_min_samples=0)
# Every piece of content below carries this word, so one search over the whole database finds any copy.
SECRET = "ZEBRA"


def _turn(i, calls=4, secret=SECRET):
    return {
        "turn_index": i,
        "input": f"{secret} question {i}",
        "output": f"{secret} answer {i}",
        "retrieved_context": [f"{secret} document"],
        "expected_min_steps": 1,
        "metadata": {"customer": f"{secret} name"},
        "tool_calls": [{"name": "search", "arguments": {"q": f"{secret} {i}"}, "result": secret}] * calls,
    }


def _drain(db_url, **settings):
    s = Settings(database_url=db_url, **{**SETTINGS, **settings})
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass


def _sweep(db_url) -> int:
    with psycopg.connect(db_url) as conn:
        return sweep(conn)


def _one(db_url, query, params=()):
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchone()


def places_holding(db_url, word=SECRET, ignore=()) -> set[str]:
    """Every table.column in the database whose text contains `word`."""
    found = set()
    with psycopg.connect(db_url) as conn:
        for table in app_tables(db_url):
            row = sql.SQL(
                "SELECT DISTINCT e.key FROM {} t, jsonb_each_text(to_jsonb(t)) e WHERE e.value LIKE %s"
            )
            for (column,) in conn.execute(row.format(sql.Identifier(table)), (f"%{word}%",)):
                found.add(f"{table}.{column}")
    return found - set(ignore)


@pytest.fixture
def shop(db_url):
    """(client, headers, db_url, set_policy) for a project that stores content."""
    _, key = make_project(db_url, "shop", store_content=True, label="k")

    def set_policy(policy):
        with psycopg.connect(db_url) as conn:
            admin.set_content(conn, "shop", policy, "FAKE")

    with make_client(db_url, **SETTINGS) as client:
        yield client, {"Authorization": f"Bearer {key}"}, db_url, set_policy


def _send(client, h, trace_id, turns):
    r = client.post("/v1/traces", json={"trace_id": trace_id, "turns": turns}, headers=h)
    assert r.status_code in (200, 201), r.text
    return r


def _pending(client, h):
    return [c["id"] for c in client.get("/v1/regressions/pending", headers=h).json()["items"]]


def _promote(client, h, case_id):
    body = {"expected_behaviour": "one search is enough", "reason": "FAKE"}
    r = client.post(f"/v1/regressions/{case_id}/promote", headers=h, json=body)
    assert r.status_code == 200, r.text


def _start_run(client, h):
    return client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()


def _answer(client, h, run, case_id, calls=1):
    body = {"case_id": case_id, "attempt": 1, "output": f"{SECRET} new answer", "expected_min_steps": 1,
            "tool_calls": [{"name": "search", "arguments": {"q": SECRET}}] * calls}  # fmt: skip
    return client.post(f"/v1/eval-runs/{run['id']}/results", json=body, headers=h)


# --- policies ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "stored"),
    [("never", (False, 0)), ("scored", (True, 0)), ("forever", (True, None)), ("30d", (True, 2_592_000)),
     ("12h", (True, 43_200))],
)  # fmt: skip
def test_policy_text_round_trips(text, stored):
    assert parse_policy(text) == stored and policy_text(*stored) == text


@pytest.mark.parametrize("text", ["", "0d", "-1d", "30", "30m", "1.5h", "always", " 30d", "30d\n"])
def test_bad_policies_are_refused(text):
    with pytest.raises(ValueError, match="unknown content policy"):
        parse_policy(text)


def test_projects_keep_their_meaning_from_before_policies(db_url):
    """store_content alone still means: keep until an operator erases it, or never store."""
    make_project(db_url, "on", store_content=True)
    make_project(db_url, "off", store_content=False)
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            "SELECT name, store_content, content_ttl_s FROM projects ORDER BY name"
        ).fetchall()
    assert [(n, policy_text(s, t)) for n, s, t in rows] == [("off", "never"), ("on", "forever")]


# --- expiry -----------------------------------------------------------------------------------------


def test_forever_and_unexpired_content_is_left_alone(shop):
    client, h, db_url, set_policy = shop
    _send(client, h, "t", [_turn(0, calls=1)])
    _drain(db_url)
    assert _sweep(db_url) == 0
    set_policy("1h")
    assert _sweep(db_url) == 0
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE turns SET created_at = now() - interval '61 minutes'")
    assert _sweep(db_url) == 1
    assert places_holding(db_url) == {"turns.metadata"}  # metadata is not content (ADR-013)


def test_content_goes_once_scored_and_the_score_stays(shop):
    client, h, db_url, set_policy = shop
    set_policy("scored")
    _send(client, h, "t", [_turn(0, calls=1)])
    assert _sweep(db_url) == 0  # not scored yet
    _drain(db_url)
    before = _one(db_url, "SELECT value, scorer_version, created_at FROM scores")
    assert _sweep(db_url) == 1
    assert _one(db_url, "SELECT value, scorer_version, created_at FROM scores") == before
    turn = _one(db_url, "SELECT * FROM turns")
    assert turn["content_erased_at"] is not None and turn["content_stored"] is False
    assert [c["name"] for c in turn["tool_calls_meta"]] == ["search"]
    assert places_holding(db_url) == {"turns.metadata"}
    got = client.get(f"/v1/turns/{turn['turn_id']}", headers=h).json()
    assert got["content_erased_at"] and got["input"] is None
    assert _sweep(db_url) == 0


def test_content_waits_for_the_reviewer(shop):
    client, h, db_url, set_policy = shop
    set_policy("scored")
    _send(client, h, "t", [_turn(0)])
    _drain(db_url)
    (case,) = _pending(client, h)
    assert _sweep(db_url) == 0
    stats = client.get("/v1/stats", headers=h).json()["content"]
    assert stats == {"policy": "scored", "turns_with_content": 1, "held_for_review": 1}
    client.post(f"/v1/regressions/{case}/discard", headers=h, json={"reason": "FAKE"})
    assert _sweep(db_url) == 1
    assert places_holding(db_url) == {"turns.metadata", "cases.snapshot"}
    assert SECRET not in str({**_one(db_url, "SELECT snapshot FROM cases")["snapshot"], "metadata": None})
    assert client.get("/v1/stats", headers=h).json()["content"]["turns_with_content"] == 0


def test_a_promoted_case_still_runs_after_its_content_is_erased(shop):
    client, h, db_url, set_policy = shop
    set_policy("scored")
    _send(client, h, "t", [_turn(0)])
    _drain(db_url)
    (case,) = _pending(client, h)
    _promote(client, h, case)
    assert _sweep(db_url) == 1
    row = _one(db_url, "SELECT * FROM cases")
    assert row["replay_input"] == f"{SECRET} question 0"  # the question is the test, so it stays
    assert "input" not in row["snapshot"] and row["snapshot"]["content_erased"] is True
    (listed,) = client.get("/v1/regressions?state=promoted", headers=h).json()["items"]
    assert listed["input"] is None and listed["has_replay_input"] is True
    assert row["snapshot"]["score"]["value"] == 0.25 and row["expected_behaviour_draft"] == ERASED

    run = _start_run(client, h)
    assert run["cases"][0]["input"] == f"{SECRET} question 0"
    assert _answer(client, h, run, case).status_code == 201
    _drain(db_url)
    assert _sweep(db_url) == 0  # the run has not been read as finished yet
    assert client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()["state"] == "passed"
    assert _sweep(db_url) == 1
    again = client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()
    assert again["state"] == "passed" and again["cases"][0]["verdict"] == "pass"


def test_an_abandoned_gate_run_does_not_keep_content_forever(shop):
    client, h, db_url, set_policy = shop
    _send(client, h, "t", [_turn(0)])
    _drain(db_url)
    (case,) = _pending(client, h)
    _promote(client, h, case)
    set_policy("scored")
    _sweep(db_url)
    run = _start_run(client, h)
    _answer(client, h, run, case)
    _drain(db_url)
    assert _sweep(db_url) == 0
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE eval_runs SET created_at = now() - interval '25 hours'")
    assert _sweep(db_url) == 1


def test_changing_to_never_clears_what_was_stored(shop):
    client, h, db_url, set_policy = shop
    _send(client, h, "t", [_turn(0, calls=1)])
    _drain(db_url)
    set_policy("never")
    assert _sweep(db_url) == 1
    _send(client, h, "t2", [_turn(0, calls=1)])
    assert _one(db_url, "SELECT count(*) AS n FROM turns WHERE content_stored")["n"] == 0


def test_a_failed_judges_error_keeps_its_kind_and_loses_its_text(shop):
    client, h, db_url, set_policy = shop
    set_policy("scored")
    _send(client, h, "t", [_turn(0, calls=1)])
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE jobs SET state = 'dead', last_error = %s", (f"JudgeError: bad JSON: {SECRET}",))
    assert _sweep(db_url) == 1
    assert _one(db_url, "SELECT last_error FROM jobs")["last_error"] == f"JudgeError: {ERASED}"


def test_only_the_project_with_the_policy_is_swept_and_batches_add_up(shop):
    client, h, db_url, set_policy = shop
    _, other = make_project(db_url, "other", store_content=True)
    _send(client, h, "t", [_turn(i, calls=1) for i in range(5)])
    _send(client, {"Authorization": f"Bearer {other}"}, "t", [_turn(0, calls=1)])
    _drain(db_url)
    set_policy("scored")
    with psycopg.connect(db_url) as conn:
        assert [sweep(conn, 2) for _ in range(4)] == [2, 2, 1, 0]
    assert _one(db_url, "SELECT count(*) AS n FROM turns WHERE content_stored")["n"] == 1


def test_two_sweeps_at_once_do_not_wait_or_repeat(shop):
    client, h, db_url, set_policy = shop
    _send(client, h, "t", [_turn(i, calls=1) for i in range(4)])
    _drain(db_url)
    set_policy("scored")
    with psycopg.connect(db_url) as one, psycopg.connect(db_url) as two:
        two.execute("SET lock_timeout = '2s'")
        two.commit()
        with one.transaction():
            assert sweep(one, 3) == 3
            assert sweep(two, 3) == 1


def test_postgres_refuses_an_erased_turn_that_still_has_content(shop):
    client, h, db_url, _ = shop
    _send(client, h, "t", [_turn(0, calls=1)])
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE turns SET content_erased_at = now()")


def test_the_worker_loop_sweeps_reports_and_survives_an_error(shop, monkeypatch):
    client, h, db_url, set_policy = shop
    _send(client, h, "t", [_turn(i, calls=1) for i in range(3)])
    _drain(db_url)
    set_policy("scored")
    stop, calls = threading.Event(), []

    def flaky(conn, limit):
        calls.append(limit)
        if len(calls) == 1:
            raise psycopg.OperationalError("FAKE outage")
        n = sweep(conn, limit)
        if n < limit:
            stop.set()
        return n

    monkeypatch.setattr("ledger.worker.sweep", flaky)
    before = METRICS.registry.get_sample_value("ledger_worker_turns_erased_total") or 0
    s = Settings(database_url=db_url, retention_sweep_s=0.01, **SETTINGS)
    with make_pool(s) as pool:
        retention_loop(pool, s, stop, batch=2)
    assert calls == [2, 2, 2]
    assert METRICS.registry.get_sample_value("ledger_worker_turns_erased_total") - before == 3
    assert METRICS.registry.get_sample_value("ledger_worker_retention_last_success_timestamp_seconds") > 0


def test_an_unexpected_error_does_not_end_the_sweeping_thread(db_url, monkeypatch, caplog):
    """If this thread died, scoring would go on and content would quietly stop being erased."""
    stop = threading.Event()
    calls = []

    def broken_once(conn, batch):
        calls.append(batch)
        if len(calls) == 1:
            raise RuntimeError("FAKE bug")
        stop.set()
        return 0

    monkeypatch.setattr("ledger.worker.sweep", broken_once)
    s = Settings(database_url=db_url, retention_sweep_s=0.01, **SETTINGS)
    with make_pool(s) as pool:
        retention_loop(pool, s, stop)
    assert len(calls) == 2
    assert "content retention sweep failed" in caplog.text and "FAKE bug" in caplog.text


# --- erasing one trace ------------------------------------------------------------------------------


def _erase(db_url, trace="t"):
    with psycopg.connect(db_url) as conn:
        return admin.erase(conn, "shop", trace, "FAKE request")


def test_erase_trace_leaves_no_copy_anywhere(shop):
    """The trace has been through everything: scored, promoted, replayed by one finished and one open run."""
    client, h, db_url, _ = shop
    _send(client, h, "t", [_turn(0), _turn(1)])
    _drain(db_url)
    first, second = _pending(client, h)
    _promote(client, h, first)
    done = _start_run(client, h)
    _answer(client, h, done, first)
    _drain(db_url)
    assert client.get(f"/v1/eval-runs/{done['id']}", headers=h).json()["state"] == "passed"
    still_open = _start_run(client, h)
    _answer(client, h, still_open, first)

    counts = _erase(db_url)
    assert counts == {"turns": 2, "gate_replays": 2, "had_content": 4, "cases_withdrawn": 2}
    assert places_holding(db_url) == set()

    assert _pending(client, h) == [] and _start_run(client, h)["cases"] == []
    past = client.get(f"/v1/eval-runs/{done['id']}", headers=h).json()
    assert past["state"] == "passed" and past["cases"][0]["verdict"] == "pass"  # history is not rewritten
    now = client.get(f"/v1/eval-runs/{still_open['id']}", headers=h).json()
    assert now["state"] == "error"  # it can no longer decide, and says so instead of passing
    assert _answer(client, h, still_open, first).status_code == 409
    log = _one(
        db_url, "SELECT actor, action, subject, reason, details FROM audit_log ORDER BY id DESC LIMIT 1"
    )
    assert (log["actor"], log["action"], log["subject"]) == ("admin:cli", "trace.erase", "trace:t")
    assert log["reason"] == "FAKE request" and log["details"] == counts


def test_a_client_retry_does_not_bring_erased_content_back(shop):
    client, h, db_url, _ = shop
    _send(client, h, "t", [_turn(0, calls=1)])
    _drain(db_url)
    _erase(db_url)
    again = _send(client, h, "t", [_turn(0, calls=1)])
    assert again.headers["Idempotent-Replay"] == "true"
    _drain(db_url)
    assert places_holding(db_url) == set()


def test_the_same_failure_later_is_a_new_case_not_a_duplicate_of_the_erased_one(shop):
    client, h, db_url, _ = shop
    _send(client, h, "t", [_turn(0)])
    _drain(db_url, dedup="structural")
    _erase(db_url)
    _send(client, h, "t2", [_turn(0)])
    _drain(db_url, dedup="structural")
    assert len(_pending(client, h)) == 1


def test_erasing_twice_and_other_traces(shop):
    client, h, db_url, _ = shop
    _send(client, h, "t", [_turn(0)])
    _send(client, h, "keep", [_turn(0)])
    _drain(db_url)
    _erase(db_url)
    assert _erase(db_url) == {"turns": 1, "gate_replays": 0, "had_content": 0, "cases_withdrawn": 0}
    assert len(_pending(client, h)) == 1
    with pytest.raises(admin.AdminError, match="no trace"):
        _erase(db_url, "missing")


def test_a_result_scored_during_an_erase_is_dropped(shop):
    """The worker has read the content and is thinking. The erase takes its lease, so nothing is written."""
    client, h, db_url, _ = shop
    _send(client, h, "t", [_turn(0)])
    s = Settings(database_url=db_url, **SETTINGS)
    real = build_handler(s)

    def slow(conn, job):
        persist = real(conn, job)
        _erase(db_url)
        return persist

    with make_pool(s) as pool:
        assert run_once(pool, slow, "w", s) is True
        assert run_once(pool, real, "w", s) is False
    assert _one(db_url, "SELECT count(*) AS n FROM scores")["n"] == 0
    assert _one(db_url, "SELECT count(*) AS n FROM cases")["n"] == 0
    assert places_holding(db_url) == set()


@pytest.mark.parametrize("what", ["new run", "new answer"])
def test_a_gate_request_that_races_an_erase_cannot_copy_the_content(shop, what):
    client, h, db_url, _ = shop
    _send(client, h, "t", [_turn(0)])
    _drain(db_url)
    (case,) = _pending(client, h)
    _promote(client, h, case)
    run = _start_run(client, h)
    got = {}

    def request():
        got["r"] = (
            client.post("/v1/eval-runs", json={"k": 1}, headers=h)
            if what == "new run"
            else _answer(client, h, run, case)
        )

    with psycopg.connect(db_url) as conn, psycopg.connect(db_url, autocommit=True) as watch:
        with conn.transaction():
            admin.erase(conn, "shop", "t", "FAKE")
            t = threading.Thread(target=request)
            t.start()
            for _ in range(500):  # until the request is really waiting on the erase
                waiting = watch.execute("SELECT count(*) FROM pg_locks WHERE NOT granted").fetchone()[0]
                if waiting:
                    break
                threading.Event().wait(0.01)
            assert waiting
        t.join(10)
    assert got["r"].status_code == (201 if what == "new run" else 409), got["r"].text
    if what == "new run":
        assert got["r"].json()["cases"] == []
    assert places_holding(db_url) == set()


# --- the admin command ------------------------------------------------------------------------------


def test_cli_sets_a_policy_and_erases(db_url, capsys, monkeypatch):
    monkeypatch.setenv("LEDGER_DATABASE_URL", db_url)
    assert admin.main(["create-project", "shop", "--content", "30d"]) == 0
    assert "content kept: 30d" in capsys.readouterr().out
    assert admin.main(["set-content", "shop", "scored", "--reason", "FAKE"]) == 0
    assert "30d -> scored" in capsys.readouterr().out
    log = _one(db_url, "SELECT action, details FROM audit_log ORDER BY id DESC LIMIT 1")
    assert log == {"action": "project.content", "details": {"from": "30d", "to": "scored"}}
    assert admin.main(["set-content", "shop", "sometimes", "--reason", "FAKE"]) == 2
    assert admin.main(["erase-trace", "shop", "nope", "--reason", "FAKE"]) == 2
    assert admin.main(["create-project", "x", "--content", "bad"]) == 2
    with pytest.raises(SystemExit):
        admin.main(["create-project", "y", "--content", "30d", "--store-content"])
