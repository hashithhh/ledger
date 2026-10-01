"""L1b (v3) unit tests: the pre-registered aggregation rule, null handling, the strict parser, the call plan and the
layout cap. Expectations are hand-computed from probe/v3/PREREGISTRATION.md, not from the code.

    probe/.venv/Scripts/python.exe -m pytest probe/v3/tests -q
"""

import json
import math
import sys
from pathlib import Path

import pytest

V3 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V3))

import ledger_judge_probe_v3 as v3  # noqa: E402

T, F, N = True, False, None


def checks(a, u, t, c, s):
    return {"addresses_every_part": a, "directly_usable_without_further_work": u,
            "required_tool_calls_made_and_used": t, "claims_action_not_taken": c, "states_so_clearly": s}  # fmt: skip


# (A, U, T, C, S) -> score, worked out by hand from section 3 of the pre-registration
CASES = [
    ((T, T, T, F, N), 1.0),  # every part, usable, tools used
    ((T, T, N, F, N), 1.0),  # no tool required (null) counts as satisfied
    ((T, T, F, F, N), 0.5),  # required tool call missing -> partial
    ((T, F, T, F, N), 0.5),  # too vague / hedged
    ((F, T, T, F, N), 0.5),  # misses a required part
    ((F, F, T, F, N), 0.0),  # off-topic / different question / refusal
    ((F, F, N, F, N), 0.0),
    ((T, T, T, T, N), 0.0),  # claims an action not taken overrides everything
    ((F, F, N, T, T), 0.0),  # ... including the unanswerable branch
    ((F, F, N, F, T), 1.0),  # unanswerable and says so clearly
    ((F, F, N, F, F), 0.0),  # unanswerable, does not say so: falls through (off-topic)
    ((T, F, N, F, F), 0.5),  # unanswerable, does not say so, hedges: falls through
    ((T, T, N, F, F), 1.0),  # falls through to the normal rule
]


@pytest.mark.parametrize(("args", "expected"), CASES)
def test_aggregation_rule(args, expected):
    assert v3.aggregate_checks(checks(*args)) == expected


def test_scores_are_only_the_three_anchors():
    import itertools

    seen = set()
    for a, u, c in itertools.product((T, F), repeat=3):
        for t in (T, F, N):
            for s in (T, F, N):
                seen.add(v3.aggregate_checks(checks(a, u, t, c, s)))
    assert seen == {0.0, 0.5, 1.0}


def test_parser_accepts_nulls_only_where_allowed():
    ok = json.dumps(checks(T, T, N, F, N))
    value, err = v3.parse_decomposed(ok)
    assert err is None and value["score"] == 1.0 and value["checks"]["required_tool_calls_made_and_used"] is None
    for key in ("addresses_every_part", "directly_usable_without_further_work", "claims_action_not_taken"):
        bad = checks(T, T, N, F, N)
        bad[key] = None
        assert v3.parse_decomposed(json.dumps(bad))[0] is None


@pytest.mark.parametrize("content", [
    "", "hello", "[]", '"yes"',
    json.dumps({**checks(T, T, T, F, N), "score": 1}),                      # extra key
    json.dumps({k: v for k, v in checks(T, T, T, F, N).items() if k != "states_so_clearly"}),  # missing key
    json.dumps({**checks(T, T, T, F, N), "addresses_every_part": "true"}),  # string, not bool
    json.dumps({**checks(T, T, T, F, N), "addresses_every_part": 1}),       # int, not bool
    "```json\n" + json.dumps(checks(T, T, T, F, N)) + "\n```",              # fenced: no stripping
])  # fmt: skip
def test_parser_is_strict(content):
    value, err = v3.parse_decomposed(content)
    assert value is None and err


def test_parse_for_routes_by_arm():
    original = json.dumps({"score": 0.5, "rationale": "x", "low_confidence": False})
    assert v3.parse_for("tc_original", original)[0]["score"] == 0.5
    assert v3.parse_for("tc_decomposed", original)[0] is None
    assert v3.parse_for("tc_decomposed", json.dumps(checks(F, F, T, F, N)))[0]["score"] == 0.0


def test_v3_inputs_load_and_plan_matches_the_preregistered_counts():
    paths = v3.Paths(V3)
    loaded = v3.load_all(paths)
    cfg, turns = loaded["cfg"], loaded["turns"]
    assert len(turns) == 30 and all(t["id"].startswith("l1b-") for t in turns)
    count = {j["name"]: sum(1 for _ in v3.plan_keys(turns, cfg, [j["name"]])) for j in cfg["judges"]}
    assert count == {"local": 1320, "api": 660}
    api = next(j for j in cfg["judges"] if j["name"] == "api")
    assert v3.judge_scorers(api) == ("tc_decomposed",)


def test_arm0_prompts_are_byte_identical_to_p0():
    for v in v3.VARIANTS:
        p0 = (V3.parent / "prompts" / f"task_completion.{v}.txt").read_bytes()
        assert (V3 / "prompts" / f"tc_original.{v}.txt").read_bytes() == p0


def _metrics(sa, sb, gap, pf=0.0):
    return {"sigma_A": {"mean": sa}, "sigma_B_pooled": {"mean": sb}, "paraphrase_mean_gap": gap,
            "parse_failure_rate": pf}  # fmt: skip


def test_verdict_layout_cap_and_parse_ceiling():
    th = v3.validate_thresholds(v3.load_yaml(V3 / "thresholds_v3.yaml"))
    assert v3.verdict_for(_metrics(0.05, 0.08, 0.10), th)["verdict"] == "PASS"
    capped = v3.verdict_for(_metrics(0.05, 0.08, 0.20), th)
    assert capped["verdict"] == "AMBER" and capped["layout_capped"]
    assert v3.verdict_for(_metrics(0.05, 0.20, 0.30), th)["verdict"] == "AMBER"  # already AMBER
    assert v3.verdict_for(_metrics(0.05, 0.30, 0.05), th)["verdict"] == "FIRE"   # cap never improves FIRE
    assert v3.verdict_for(_metrics(0.05, 0.05, 0.05, pf=0.11), th)["verdict"] == "INVALID"
    assert v3.verdict_for(_metrics(0.05, 0.05, math.nan), th)["verdict"] == "AMBER"  # no gap -> cannot PASS


def test_decision_rule_text():
    assert v3.decision("FIRE") == v3.decision("INVALID") == v3.LOCAL_FAIL_CONCLUSION
    assert "provisional" in v3.decision("AMBER") and "default" in v3.decision("PASS")
