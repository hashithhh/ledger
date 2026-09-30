"""Structural-signature dedup (vault 3.3): failing scorer + tool-call sequence + normalised error.

A new candidate whose signature matches an existing root case (same project and scorer) is folded
as a duplicate, recorded as decided by `dedup:structural-v1` with a reason and an audit row.
"""

from pathlib import Path

import psycopg
from conftest import make_client, make_project

from ledger import dedup
from ledger import workload as wl
from ledger.config import Settings
from ledger.db import make_pool
from ledger.examples.seeded_agent import SeededAgent
from ledger.scorers.base import TurnView
from ledger.scorers.programmatic import ToolCallCorrectnessScorer
from ledger.scoring import build_handler
from ledger.worker import run_once

WORKLOAD = wl.load_workload(Path(__file__).resolve().parents[1] / "workloads" / "synthetic-helpdesk.json")


def _snap(scorer, calls, problems=(), meta=False):
    snap = {"score": {"scorer": scorer, "details": {"problems": list(problems)}}}
    snap["tool_calls_meta" if meta else "tool_calls"] = calls
    return snap


def _seeded_snapshot(question):
    """The tool-call-correctness failure the seeded agent's schema break really produces."""
    r = SeededAgent(["tool_schema_break"])(question, WORKLOAD.documents)
    view = TurnView(
        turn_id="0" * 64, project_id=1, content_stored=True, input=question["question"], output=r["output"],
        retrieved_context=r["retrieved_context"], tool_calls=r["tool_calls"], tool_calls_meta=[],
        tools_declared=r["tools"], agent_model=r["model"], expected_min_steps=1, metadata={},
    )  # fmt: skip
    score = ToolCallCorrectnessScorer().score(view)
    return _snap("tool_call_correctness", r["tool_calls"], score.details["problems"])


def test_normalise_strips_quoted_values_numbers_and_case():
    assert dedup.normalise("call 3 'lookup': arguments invalid ('A-17' is not of type 'integer')") == (
        "call <n> <s>: arguments invalid (<s> is not of type <s>)"
    )
    assert dedup.normalise('Timeout after 30.5s talking to "db-7"') == "timeout after <n>s talking to <s>"


def test_same_failure_on_different_questions_has_one_signature():
    a, b = _seeded_snapshot(WORKLOAD.questions[0]), _seeded_snapshot(WORKLOAD.questions[100])
    assert a["tool_calls"][0]["arguments"] != b["tool_calls"][0]["arguments"]
    sig_a, sig_b = dedup.structural_signature(a), dedup.structural_signature(b)
    assert sig_a == sig_b and sig_a.startswith("structural-v1:")


def test_signature_separates_scorer_tool_sequence_and_error():
    one = [{"name": "search", "arguments": {}}]
    base = dedup.structural_signature(_snap("path_efficiency", one))
    assert dedup.structural_signature(_snap("task_completion", one)) != base
    assert dedup.structural_signature(_snap("path_efficiency", one * 4)) != base
    failing = [{"name": "search", "arguments": {}, "error": "Timeout after 30s"}]
    assert dedup.structural_signature(_snap("path_efficiency", failing)) != base
    other_tool = [{"name": "refund", "arguments": {}}]
    assert dedup.structural_signature(_snap("path_efficiency", other_tool)) != base


def test_repeat_counts_are_bucketed_and_arguments_ignored():
    call = {"name": "search", "arguments": {"q": "x"}}
    other = {"name": "search", "arguments": {"q": "completely different"}}
    assert dedup.structural_signature(_snap("s", [call] * 4)) == dedup.structural_signature(
        _snap("s", [other] * 7)
    )
    assert dedup.signature_parts(_snap("s", [call] * 4))["tools"] == ["search x3+"]
    assert dedup.signature_parts(_snap("s", [call, call]))["tools"] == ["search x2"]


def test_metadata_only_snapshots_use_tool_names_and_error_flags_only():
    calls = [{"name": "search", "error": True, "duration_ms": 12.0}]  # ingest's tool_calls_meta shape
    parts = dedup.signature_parts(_snap("path_efficiency", calls, meta=True))
    assert parts["tools"] == ["search"] and parts["errors"] == ["error"]


# --- in the pipeline


def _turn(i, calls, name="search"):
    return {"turn_index": i, "input": f"FAKE q{i}", "output": f"FAKE a{i}", "expected_min_steps": 1,
            "tool_calls": [{"name": name, "arguments": {"q": f"x{i}"}}] * calls}  # fmt: skip


def _run(db_url, turns, dedup_mode="structural"):
    _, key = make_project(db_url, "demo", store_content=True)
    s = Settings(
        database_url=db_url, scorers=("path_efficiency",), cold_start_min_samples=0, dedup=dedup_mode
    )
    with make_client(db_url, scorers=("path_efficiency",)) as client:
        r = client.post(
            "/v1/traces", json={"trace_id": "t", "turns": turns}, headers={"Authorization": f"Bearer {key}"}
        )
        assert r.status_code == 201
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass
    with psycopg.connect(db_url) as conn:
        cases = conn.execute(
            "SELECT c.id, u.turn_index, c.state, c.duplicate_of, c.decided_by, c.decision_reason, "
            "c.signature FROM cases c JOIN turns u USING (turn_id) ORDER BY u.turn_index"
        ).fetchall()
        audit = conn.execute("SELECT actor, action, subject, reason FROM audit_log ORDER BY id").fetchall()
    return cases, audit


def test_a_matching_candidate_is_folded_as_a_duplicate_and_audited(db_url):
    cases, audit = _run(db_url, [_turn(0, 4), _turn(1, 5), _turn(2, 4, name="refund")])
    (root_id, _, root_state, _, _, _, root_sig), (dup_id, _, state, dup_of, by, reason, sig), third = cases
    assert root_state == "pending" and third[2] == "pending"  # different tool: a different failure
    assert (state, dup_of, by, sig) == ("duplicate", root_id, "dedup:structural-v1", root_sig)
    assert f"case {root_id}" in reason
    assert audit == [("dedup:structural-v1", "case.duplicate", f"case:{dup_id}", reason)]


def test_dedup_off_still_records_signatures_but_folds_nothing(db_url):
    cases, audit = _run(db_url, [_turn(0, 4), _turn(1, 5)], dedup_mode="off")
    assert [c[2] for c in cases] == ["pending", "pending"] and cases[0][6] == cases[1][6] and audit == []


def test_folding_is_off_by_default_after_l4():
    """ADR-017: L4 measured structural precision 49% (kill threshold P < 70% fired), so the default only
    records signatures; folding is an explicit opt-in (LEDGER_DEDUP=structural)."""
    assert Settings(database_url="postgresql://unused").dedup == "off"
