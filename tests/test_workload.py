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
                      "agent_errors": 0}  # fmt: skip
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
