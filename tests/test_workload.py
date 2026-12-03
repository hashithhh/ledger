"""Scripted-workload runner (vault 1.9): drive an agent through a scripted question set and ingest.

Ships with a SYNTHETIC workload (owner decision 2026-09-30); the owner runs it on real documents for L2.
"""

import importlib.util
import json
from pathlib import Path

import httpx
import psycopg
import pytest

from ledger import workload as wl
from ledger.client import LedgerClient

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = ROOT / "workloads" / "synthetic-helpdesk.json"


def _generator():
    spec = importlib.util.spec_from_file_location("gen", ROOT / "scripts" / "make_synthetic_workload.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _echo_agent(question, documents):
    doc = documents[question["doc_ids"][0]]
    call = {"name": "search_handbook", "arguments": {"query": question["question"]}}
    return {"output": f"FAKE: {doc['text'][:40]}", "retrieved_context": [doc["text"]], "model": "echo-model",
            "tool_calls": [call]}  # fmt: skip


def _small(tmp_path, **overrides):
    doc = {
        "name": "tiny",
        "dataset": "synthetic",
        "documents": [{"id": "d1", "title": "FAKE doc", "text": "FAKE: zone A takes 2 days."}],
        "questions": [
            {"id": f"q{i}", "question": f"FAKE question {i}", "doc_ids": ["d1"], "expected": "2 days"}
            for i in range(3)
        ],
    }
    doc.update(overrides)
    path = tmp_path / "w.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


# --- the shipped synthetic workload


def test_shipped_workload_is_exactly_the_generator_output():
    assert SHIPPED.read_text(encoding="utf-8") == _generator().render()


def test_shipped_workload_is_synthetic_and_big_enough_for_l2_shape():
    w = wl.load_workload(SHIPPED)
    assert w.dataset == "synthetic" and len(w.questions) >= 200
    assert {q["doc_ids"][0] for q in w.questions} == set(w.documents)


# --- loading / validation


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"dataset": ""}, "dataset"),
        ({"name": "has space"}, "name"),
        ({"questions": [{"id": "q", "question": "x", "doc_ids": ["missing"]}]}, "unknown document"),
        ({"questions": [{"id": "q", "question": "x"}, {"id": "q", "question": "y"}]}, "duplicate"),
        ({"questions": [{"id": "q", "question": "  "}]}, "question"),
        ({"questions": []}, "no questions"),
    ],
)
def test_invalid_workloads_are_rejected(tmp_path, overrides, match):
    with pytest.raises(wl.WorkloadError, match=match):
        wl.load_workload(_small(tmp_path, **overrides))


# --- running


def test_run_ingests_one_trace_per_question_with_labels(tmp_path, live_api):
    base_url, key, _, db_url = live_api
    w = wl.load_workload(_small(tmp_path))
    with LedgerClient(base_url, key) as client:
        report = wl.run_workload(w, _echo_agent, client, run_label="r1", agent_name="echo")
    agent_seconds = report.pop("agent_seconds")
    assert report == {"workload": "tiny", "dataset": "synthetic", "run_label": "r1", "questions": 3,
                      "ingested_new": 3, "replayed": 0, "conflicts": 0, "failed": 0,
                      "agent_errors": 0, "offset": 0, "asked": 3, "stopped_early": False,
                      "resume_offset": 3}  # fmt: skip
    assert agent_seconds >= 0
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            "SELECT t.trace_id, t.agent, t.metadata->>'dataset', u.input, u.agent_model "
            "FROM traces t JOIN turns u USING (project_id, trace_id) ORDER BY t.trace_id"
        ).fetchall()
    assert [r[0] for r in rows] == ["wl-tiny-r1-q0", "wl-tiny-r1-q1", "wl-tiny-r1-q2"]
    assert all(r[1:] == ("echo", "synthetic", r[3], "echo-model") for r in rows)
    assert rows[0][3] == "FAKE question 0"


def test_rerun_with_the_same_label_is_an_idempotent_replay(tmp_path, live_api):
    base_url, key, _, _ = live_api
    w = wl.load_workload(_small(tmp_path))
    with LedgerClient(base_url, key) as client:
        wl.run_workload(w, _echo_agent, client, run_label="r1")
        again = wl.run_workload(w, _echo_agent, client, run_label="r1")
        other = wl.run_workload(w, _echo_agent, client, run_label="r2")
    assert (again["ingested_new"], again["replayed"]) == (0, 3)
    assert (other["ingested_new"], other["replayed"]) == (3, 0)


def test_agent_failures_are_recorded_as_turns_not_hidden(tmp_path, live_api):
    base_url, key, _, db_url = live_api

    def flaky(question, documents):
        if question["id"] == "q1":
            raise TimeoutError("FAKE agent timeout")
        return _echo_agent(question, documents)

    with LedgerClient(base_url, key) as client:
        report = wl.run_workload(wl.load_workload(_small(tmp_path)), flaky, client, run_label="r1")
    assert (report["agent_errors"], report["ingested_new"]) == (1, 3)
    with psycopg.connect(db_url) as conn:
        output, meta = conn.execute(
            "SELECT output, metadata FROM turns WHERE trace_id = 'wl-tiny-r1-q1'"
        ).fetchone()
    assert output is None and meta["agent_error"] == "TimeoutError: FAKE agent timeout"


def test_limit_runs_the_first_n_questions(tmp_path):
    sent = []

    class Rec:
        def ingest(self, payload):
            sent.append(payload["trace_id"])
            return {}, False

    report = wl.run_workload(wl.load_workload(_small(tmp_path)), _echo_agent, Rec(), run_label="r1", limit=2)
    assert sent == ["wl-tiny-r1-q0", "wl-tiny-r1-q1"] and report["questions"] == 2


def test_run_label_must_be_trace_id_safe(tmp_path):
    with pytest.raises(wl.WorkloadError, match="run_label"):
        wl.run_workload(wl.load_workload(_small(tmp_path)), _echo_agent, object(), run_label="bad label")


def test_http_agent_posts_question_and_parses_the_reply():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(
            200, json={"output": "FAKE answer", "retrieved_context": ["FAKE ctx"], "model": "m"}
        )

    agent = wl.http_agent("http://agent.test/answer", transport=httpx.MockTransport(handler))
    result = agent({"id": "q0", "question": "FAKE q", "doc_ids": ["d1"]}, {"d1": {"id": "d1"}})
    assert result == {"output": "FAKE answer", "retrieved_context": ["FAKE ctx"], "model": "m"}
    assert seen == [{"question_id": "q0", "question": "FAKE q"}]


def test_http_agent_error_status_is_an_agent_error():
    agent = wl.http_agent(
        "http://agent.test/answer", transport=httpx.MockTransport(lambda r: httpx.Response(500))
    )
    with pytest.raises(wl.AgentError, match="500"):
        agent({"id": "q0", "question": "FAKE q"}, {})


def test_callable_agent_is_loaded_by_import_path():
    assert wl.load_agent("json:dumps") is json.dumps
    with pytest.raises(wl.WorkloadError, match="module:function"):
        wl.load_agent("no-colon")


def test_a_non_deterministic_agent_rerun_is_reported_as_conflicts(tmp_path, live_api):
    base_url, key, _, _ = live_api
    counter = iter(range(100))

    def drifting(question, documents):
        return {"output": f"FAKE answer {next(counter)}"}

    w = wl.load_workload(_small(tmp_path))
    with LedgerClient(base_url, key) as client:
        wl.run_workload(w, drifting, client, run_label="r1")
        again = wl.run_workload(w, drifting, client, run_label="r1")
    assert (again["conflicts"], again["ingested_new"], again["failed"]) == (3, 0, 0)


# --- pacing and resuming (L2 on a rate-limited Nexus) ------------------------------------------


class _Rec:
    def __init__(self):
        self.ids = []

    def ingest(self, payload):
        self.ids.append(payload["trace_id"])
        return payload["trace_id"], False


def _many(tmp_path, n):
    qs = [{"id": f"q{i}", "question": f"FAKE question {i}"} for i in range(n)]
    return wl.load_workload(_small(tmp_path, questions=qs, documents=[]))


def test_offset_skips_the_first_questions_and_reports_where_to_resume(tmp_path):
    rec = _Rec()
    report = wl.run_workload(_many(tmp_path, 5), lambda q, d: {"output": "ok"}, rec, run_label="r1",
                             offset=2, limit=2)  # fmt: skip
    assert rec.ids == ["wl-tiny-r1-q2", "wl-tiny-r1-q3"]
    assert (report["offset"], report["asked"], report["resume_offset"]) == (2, 2, 4)
    assert report["stopped_early"] is False


def test_offset_outside_the_set_is_rejected(tmp_path):
    with pytest.raises(wl.WorkloadError, match="offset"):
        wl.run_workload(_many(tmp_path, 3), _echo_agent, _Rec(), run_label="r1", offset=4)


def test_min_interval_spaces_agent_calls_start_to_start(tmp_path):
    now = [0.0]
    slept = []

    def sleep(seconds):
        slept.append(round(seconds, 6))
        now[0] += seconds

    def slow_agent(q, d):
        now[0] += 1.0  # each call takes 1 s of fake time
        return {"output": "ok"}

    wl.run_workload(_many(tmp_path, 3), slow_agent, _Rec(), run_label="r1", min_interval=4.0,
                    sleep=sleep, clock=lambda: now[0])  # fmt: skip
    assert slept == [3.0, 3.0]  # no wait before the first call; 4 s between starts afterwards


def test_no_pacing_by_default(tmp_path):
    wl.run_workload(_many(tmp_path, 3), lambda q, d: {"output": "ok"}, _Rec(), run_label="r1",
                    sleep=lambda s: pytest.fail("slept without --min-interval"))  # fmt: skip


def test_an_error_streak_stops_the_run_and_resume_points_at_its_first_question(tmp_path):
    def quota_spent_after_two(q, d):
        if int(q["id"][1:]) >= 2:
            raise RuntimeError("HTTP 502 (upstream 429)")
        return {"output": "ok"}

    rec = _Rec()
    report = wl.run_workload(_many(tmp_path, 10), quota_spent_after_two, rec, run_label="r1",
                             max_consecutive_errors=3)  # fmt: skip
    assert report["stopped_early"] is True
    assert report["asked"] == 5 and report["agent_errors"] == 3
    assert len(rec.ids) == 5  # the errored turns are still ingested, as data
    assert report["resume_offset"] == 2


def test_an_isolated_error_does_not_stop_the_run(tmp_path):
    def one_blip(q, d):
        if q["id"] == "q1":
            raise RuntimeError("blip")
        return {"output": "ok"}

    report = wl.run_workload(_many(tmp_path, 4), one_blip, _Rec(), run_label="r1", max_consecutive_errors=2)
    assert report["stopped_early"] is False and report["asked"] == 4 and report["resume_offset"] == 4


def test_cli_exit_code_3_when_stopped_on_an_error_streak(tmp_path, monkeypatch, capsys):
    path = tmp_path / "w.json"
    qs = [{"id": f"q{i}", "question": f"FAKE question {i}"} for i in range(4)]
    path.write_text(json.dumps({"name": "tiny", "dataset": "synthetic", "questions": qs}), encoding="utf-8")

    class Client(_Rec):
        def __init__(self, *a, **k):
            super().__init__()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("ledger.client.LedgerClient", Client)
    monkeypatch.setenv("FAKE_KEY", "k")
    monkeypatch.setattr(wl, "load_agent", lambda ref: lambda q, d: (_ for _ in ()).throw(RuntimeError("x")))
    code = wl.main([str(path), "--run-label", "r1", "--agent", "m:f", "--ledger-url", "http://127.0.0.1:1",
                    "--api-key-env", "FAKE_KEY", "--max-consecutive-errors", "2"])  # fmt: skip
    report = json.loads(capsys.readouterr().out)
    assert code == 3 and report["resume_offset"] == 0 and report["asked"] == 2


def test_runbook_path_b_count_sql_counts_answered_questions_once(tmp_path, live_api):
    """docs/runbooks/L2-nexus-run.md 'Count for Path B': errors and the smoke label are excluded."""
    import re

    base_url, key, project, db_url = live_api
    text = (ROOT / "docs" / "runbooks" / "L2-nexus-run.md").read_text(encoding="utf-8")
    sql = re.search(r"### Count for Path B.*?```sql\n(.*?)```", text, re.S).group(1)
    sql = sql.replace("'nexus-l2'", "%s")
    qs = [{"id": f"q{i}", "question": f"FAKE question {i}"} for i in range(5)]
    w = wl.load_workload(_small(tmp_path, questions=qs, documents=[], dataset="nexus-scripted-workload"))

    def errors_from_q3(q, d):
        if int(q["id"][1:]) >= 3:
            raise RuntimeError("HTTP 502")
        return {"output": "ok"}

    def count():
        with psycopg.connect(db_url) as conn:
            return conn.execute(sql, (project,)).fetchone()[0]

    ok = lambda q, d: {"output": "ok"}  # noqa: E731
    with LedgerClient(base_url, key) as client:
        wl.run_workload(w, ok, client, run_label="p02-smoke", limit=2)
        assert count() == 0  # the smoke label never counts
        first = wl.run_workload(w, errors_from_q3, client, run_label="a", max_consecutive_errors=2)
        assert (first["resume_offset"], first["agent_errors"], count()) == (3, 2, 3)  # errored turns excluded
        wl.run_workload(w, ok, client, run_label="b", offset=first["resume_offset"])
        assert count() == 5
        wl.run_workload(w, ok, client, run_label="c", offset=1)  # a wrong offset re-asks q1..q4
        assert count() == 5  # each question id counts once


def test_infinite_interval_is_refused_before_the_first_call(tmp_path):
    with pytest.raises(wl.WorkloadError, match="interval"):
        wl.run_workload(
            _many(tmp_path, 1),
            lambda q, d: pytest.fail("called"),
            _Rec(),
            run_label="r",
            min_interval=float("inf"),
        )
