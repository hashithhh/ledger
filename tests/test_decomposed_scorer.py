"""Parity with the frozen L1b scorer, and its real service integration."""

import ast
import itertools
import json

import httpx
import psycopg
import pytest
from conftest import ROOT, make_client, make_project
from test_scorer_interface import turn_view

from ledger.config import Settings
from ledger.db import make_pool
from ledger.scorers import build_scorers
from ledger.scorers.base import NotScorable
from ledger.scorers.decomposed import (
    CHECK_KEYS,
    NULLABLE_KEYS,
    DecomposedTaskCompletionScorer,
    aggregate_checks,
    parse_decomposed,
)
from ledger.scorers.judge import JudgeClient, JudgeConfig, JudgeError
from ledger.scorers.llm import PROMPTS_DIR, TaskCompletionScorer
from ledger.scoring import build_handler
from ledger.worker import run_once

CHECKS = dict(zip(CHECK_KEYS, (True, True, True, False, None), strict=True))


def probe_functions():
    tree = ast.parse((ROOT / "probe/v3/ledger_judge_probe_v3.py").read_text(encoding="utf-8"))
    nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in {"aggregate_checks", "parse_decomposed"}
    ]
    namespace = {"json": json, "CHECK_KEYS": CHECK_KEYS, "NULLABLE_KEYS": NULLABLE_KEYS}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "frozen_l1b_subset", "exec"), namespace)  # noqa: S102
    return namespace


def judge_transport(replies):
    bodies = []
    replies = iter(replies)

    def respond(request):
        bodies.append(json.loads(request.content))
        content = next(replies)
        return httpx.Response(
            200,
            json={
                "model": "fake-l1b",
                "usage": {"total_tokens": 10},
                "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            },
        )

    return httpx.MockTransport(respond), bodies


def scorer(replies):
    transport, bodies = judge_transport(replies)
    judge = JudgeClient(
        JudgeConfig(base_url="http://fake/v1", model="fake-l1b", temperature=0.3),
        transport=transport,
    )
    return DecomposedTaskCompletionScorer(judge), bodies


def test_prompt_and_all_72_check_combinations_match_frozen_l1b():
    source = ROOT / "probe/v3/prompts/tc_decomposed.canonical.txt"
    assert (PROMPTS_DIR / source.name).read_bytes().replace(b"\r\n", b"\n") == (
        source.read_bytes().replace(b"\r\n", b"\n")
    )
    probe = probe_functions()
    for values in itertools.product(
        (True, False), (True, False), (True, False, None), (True, False), (True, False, None)
    ):
        checks = dict(zip(CHECK_KEYS, values, strict=True))
        assert aggregate_checks(checks) == probe["aggregate_checks"](checks)
        assert parse_decomposed(json.dumps(checks)) == probe["parse_decomposed"](json.dumps(checks))


@pytest.mark.parametrize(
    "reply",
    [
        "",
        None,
        "[]",
        "null",
        "{}",
        "not JSON",
        "true",
        json.dumps({**CHECKS, "addresses_every_part": 1}),
        json.dumps({**CHECKS, "claims_action_not_taken": None}),
        json.dumps({**CHECKS, "states_so_clearly": "true"}),
        json.dumps({**CHECKS, "extra": False}),
        "code fence: " + json.dumps(CHECKS),
    ],
)
def test_invalid_replies_match_the_frozen_parser(reply):
    assert parse_decomposed(reply) == probe_functions()["parse_decomposed"](reply)


def test_retry_is_identical_and_score_carries_checks_and_null_confidence():
    instance, bodies = scorer(["invalid", json.dumps(CHECKS)])
    result = instance.score(turn_view())
    assert len(bodies) == 2 and bodies[0] == bodies[1]
    assert result.value == 1.0 and result.low_confidence
    assert result.rationale.startswith("computed from checks:")
    assert result.details["checks"] == CHECKS
    assert result.details["parse_attempts"] == 2
    assert "/v2-decomposed/" in instance.version
    assert "fake-l1b" in instance.version


def test_all_boolean_checks_do_not_invent_uncertainty():
    instance, _ = scorer([json.dumps({**CHECKS, "states_so_clearly": False})])
    assert instance.score(turn_view()).low_confidence is False


def test_two_bad_replies_raise_a_retryable_judge_error():
    instance, bodies = scorer(["bad", "bad"])
    with pytest.raises(JudgeError, match="strict parse twice"):
        instance.score(turn_view())
    assert len(bodies) == 2


def test_oversized_integer_is_a_parse_failure_and_gets_one_retry():
    invalid = json.dumps(CHECKS).replace("true", "1" * 5000, 1)
    instance, bodies = scorer([invalid, json.dumps(CHECKS)])
    assert instance.score(turn_view()).value == 1.0
    assert len(bodies) == 2


def test_metadata_only_turn_is_refused_before_a_judge_call():
    instance, bodies = scorer([])
    with pytest.raises(NotScorable):
        instance.score(turn_view(content_stored=False))
    assert bodies == []


def test_opt_in_keeps_the_four_dimensions_and_original_default():
    instance, _ = scorer([])
    assert isinstance(build_scorers(("task_completion",), instance._judge)[0], TaskCompletionScorer)
    selected = build_scorers(("task_completion",), instance._judge, task_completion_mode="decomposed")
    assert isinstance(selected[0], DecomposedTaskCompletionScorer)
    assert selected[0].name == "task_completion"
    with pytest.raises(ValueError, match="LEDGER_TASK_COMPLETION_MODE"):
        build_scorers(("path_efficiency",), None, task_completion_mode="typo")


def test_decomposed_worker_persists_a_score_and_proposes_a_case(db_url):
    _, key = make_project(db_url, "l1b-service", store_content=True)
    headers = {"Authorization": f"Bearer {key}"}
    options = dict(
        scorers=("task_completion",),
        task_completion_mode="decomposed",
        judge_base_url="http://fake/v1",
        judge_model="fake-l1b",
        judge_temperature="0.3",
        cold_start_min_samples=0,
    )
    checks = {**CHECKS, "claims_action_not_taken": True}
    transport, bodies = judge_transport([json.dumps(checks)])
    settings = Settings(database_url=db_url, **options)
    with make_client(db_url, **options) as client:
        response = client.post(
            "/v1/traces",
            headers=headers,
            json={
                "trace_id": "l1b-service-test",
                "turns": [{"turn_index": 0, "input": "FAKE question", "output": "FAKE answer"}],
            },
        )
        assert response.status_code == 201
        with make_pool(settings) as pool:
            pool.wait()
            assert run_once(pool, build_handler(settings, transport), "l1b-test", settings)
        cases = client.get("/v1/regressions/pending", headers=headers).json()["items"]
        assert len(cases) == 1 and cases[0]["score_value"] == 0.0
        assert "/v2-decomposed/" in cases[0]["scorer_version"]
    assert len(bodies) == 1
    with psycopg.connect(db_url) as conn:
        value, rationale, low, details = conn.execute(
            "SELECT value, rationale, low_confidence, details FROM scores"
        ).fetchone()
    assert value == 0 and low and "claims_action_not_taken=true" in rationale
    assert details["checks"] == checks
