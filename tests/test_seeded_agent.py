"""Seeded-failure example agent (vault 1.10): known, switchable failure modes = ground truth.

Deterministic (no LLM), SYNTHETIC workload only. Reported separately and labelled synthetic.
"""

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import psycopg
import pytest

from ledger import workload as wl
from ledger.client import LedgerClient
from ledger.examples import seeded_agent as sa
from ledger.scorers.base import TurnView
from ledger.scorers.programmatic import PathEfficiencyScorer, ToolCallCorrectnessScorer

WORKLOAD = wl.load_workload(Path(__file__).resolve().parents[1] / "workloads" / "synthetic-helpdesk.json")
Q = WORKLOAD.questions


def _view(result):
    return TurnView(
        turn_id="0" * 64, project_id=1, content_stored=True, input="FAKE", output=result["output"],
        retrieved_context=result["retrieved_context"], tool_calls=result["tool_calls"],
        tool_calls_meta=[{"name": c["name"], "error": c.get("error")} for c in result["tool_calls"]],
        tools_declared=result["tools"], agent_model=result["model"],
        expected_min_steps=result["expected_min_steps"], metadata={},
    )  # fmt: skip


def test_the_unchanged_agent_answers_every_question_correctly():
    agent = sa.SeededAgent()
    wrong = [q["id"] for q in Q if agent(q, WORKLOAD.documents)["output"] != q["expected"]]
    assert wrong == []


def test_the_unchanged_agent_passes_both_programmatic_scorers():
    result = sa.SeededAgent()(Q[0], WORKLOAD.documents)
    assert ToolCallCorrectnessScorer().score(_view(result)).value == 1.0
    assert PathEfficiencyScorer().score(_view(result)).value == 1.0
    assert result["metadata"]["seeded"] == []


def test_five_regression_kinds_exist():
    assert set(sa.REGRESSIONS) == {"prompt_change", "tool_schema_break", "retrieval_degrade", "hallucination",
                                   "path_loop"}  # fmt: skip


def test_prompt_change_gives_a_non_answer_with_intact_retrieval():
    base, broken = (
        sa.SeededAgent()(Q[0], WORKLOAD.documents),
        sa.SeededAgent(["prompt_change"])(Q[0], WORKLOAD.documents),
    )
    assert broken["output"] != Q[0]["expected"] and Q[0]["expected"] not in broken["output"]
    assert broken["retrieved_context"] == base["retrieved_context"]


def test_tool_schema_break_is_caught_by_tool_call_correctness():
    result = sa.SeededAgent(["tool_schema_break"])(Q[0], WORKLOAD.documents)
    score = ToolCallCorrectnessScorer().score(_view(result))
    assert score.value == 0.0 and "arguments invalid" in score.rationale
    assert result["output"] == Q[0]["expected"]  # isolated: only the tool call regressed


def test_retrieval_degrade_retrieves_the_wrong_document_and_answers_from_it():
    for q in Q[:40]:
        result = sa.SeededAgent(["retrieval_degrade"])(q, WORKLOAD.documents)
        assert result["metadata"]["doc_id"] != q["doc_ids"][0]
        assert result["output"] != q["expected"]
        assert result["output"] in result["retrieved_context"][0]  # grounded in what it retrieved


def test_hallucination_states_numbers_absent_from_the_context():
    numeric = [q for q in Q if any(ch.isdigit() for ch in q["expected"])]
    for q in numeric[:40]:
        result = sa.SeededAgent(["hallucination"])(q, WORKLOAD.documents)
        claimed = {tok.strip(".,;:") for tok in result["output"].split() if any(c.isdigit() for c in tok)}
        context = " ".join(result["retrieved_context"])
        assert claimed and all(tok not in context for tok in claimed)


def test_path_loop_is_caught_by_path_efficiency():
    result = sa.SeededAgent(["path_loop"])(Q[0], WORKLOAD.documents)
    assert PathEfficiencyScorer().score(_view(result)).value <= 0.25
    assert result["output"] == Q[0]["expected"]


def test_rate_selects_a_deterministic_subset():
    agent = sa.SeededAgent(["prompt_change"], rate=0.5)
    hit = [q["id"] for q in Q if agent(q, WORKLOAD.documents)["metadata"]["seeded"]]
    again = [q["id"] for q in Q if agent(q, WORKLOAD.documents)["metadata"]["seeded"]]
    assert hit == again and 0.35 * len(Q) < len(hit) < 0.65 * len(Q)


@pytest.mark.parametrize("bad", [["nope"], ["prompt_change", "nope"]])
def test_unknown_regressions_are_rejected(bad):
    with pytest.raises(ValueError, match="nope"):
        sa.SeededAgent(bad)


@pytest.mark.parametrize("rate", [-0.1, 1.5])
def test_rate_is_a_fraction(rate):
    with pytest.raises(ValueError, match="rate"):
        sa.SeededAgent(["prompt_change"], rate=rate)


def test_module_agent_reads_regressions_from_the_environment(monkeypatch):
    monkeypatch.setenv("LEDGER_SEEDED_REGRESSIONS", "prompt_change")
    monkeypatch.setenv("LEDGER_SEEDED_RATE", "1")
    assert sa.agent(Q[0], WORKLOAD.documents)["metadata"]["seeded"] == ["prompt_change"]
    monkeypatch.setenv("LEDGER_SEEDED_REGRESSIONS", "")
    assert sa.agent(Q[0], WORKLOAD.documents)["output"] == Q[0]["expected"]


def test_http_mode_serves_the_same_answers():
    server = ThreadingHTTPServer(("127.0.0.1", 0), sa.handler(sa.SeededAgent(), WORKLOAD.documents))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        agent = wl.http_agent(f"http://127.0.0.1:{server.server_port}/answer")
        result = agent({"id": Q[5]["id"], "question": Q[5]["question"]}, {})
    finally:
        server.shutdown()
    assert result["output"] == Q[5]["expected"]
    json.dumps(result)


def test_seeded_run_end_to_end_records_ground_truth(live_api):
    base_url, key, _, db_url = live_api  # live_api's project opts in to content storage (ADR-013)
    with LedgerClient(base_url, key) as client:
        report = wl.run_workload(WORKLOAD, sa.SeededAgent(["tool_schema_break"]), client, run_label="seeded",
                                 agent_name="seeded-agent", limit=10)  # fmt: skip
    assert report["ingested_new"] == 10 and report["agent_errors"] == 0
    with psycopg.connect(db_url) as conn:
        rows = conn.execute("SELECT metadata, tools_declared, expected_min_steps FROM turns").fetchall()
    assert len(rows) == 10
    for meta, tools, min_steps in rows:
        assert meta["agent"]["seeded"] == ["tool_schema_break"]
        assert tools[0]["name"] == "search_handbook" and min_steps == 1
