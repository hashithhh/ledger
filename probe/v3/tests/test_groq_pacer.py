"""Proof that tools/run_groq.py (the Groq pacing wrapper used for the L1b Groq arm) changes only timing and the
request-count budget: not request payloads, not response handling/parsing, not retries.

The wrapper is imported exactly as committed (it reads results/calls.jsonl read-only at import). HTTP goes to an
httpx.MockTransport; no network. The frozen runner's own JudgeClient.post / post_with_retry are the baseline.
"""
import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest

V3 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V3))
import ledger_judge_probe_v3 as p  # noqa: E402

API = next(j for j in p.load_yaml(V3 / "config.yaml")["judges"] if j["name"] == "api")
LOCAL = next(j for j in p.load_yaml(V3 / "config.yaml")["judges"] if j["name"] == "local")
CHECKS = {"addresses_every_part": True, "directly_usable_without_further_work": True,
          "required_tool_calls_made_and_used": None, "claims_action_not_taken": False, "states_so_clearly": None}
OK = (200, {"choices": [{"message": {"content": json.dumps(CHECKS)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}, "model": "openai/gpt-oss-120b"},
      {"x-ratelimit-remaining-tokens": "7985"})
R429 = (429, {"error": {"message": "Rate limit reached"}}, {"retry-after": "0"})
R400 = (400, {"error": {"message": "Generated JSON does not match the expected schema", "code": "json_validate_failed"}}, {})
MSGS = [{"role": "user", "content": "rendered prompt"}]


@pytest.fixture
def pacer(monkeypatch):
    if not (V3 / "results" / "calls.jsonl").exists():
        pytest.skip("the wrapper reads results/calls.jsonl at import; not present")
    orig_post, orig_plan, orig_parse = p.JudgeClient.post, p.plan_keys, p.parse_for
    spec = importlib.util.spec_from_file_location("groq_pacer_under_test", V3 / "tools" / "run_groq.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "MIN_GAP_S", 0.0)  # timing is what the wrapper may change; zeroed for speed
    monkeypatch.setattr(p, "_sleep", lambda s: None)  # the runner's own retry backoff, same for both sides
    monkeypatch.setenv("GROQ_API_KEY", "test-value-not-a-key")
    yield mod, orig_post, orig_plan, orig_parse
    p.JudgeClient.post, p.plan_keys = orig_post, orig_plan


def _client(judge, script):
    seen, it = [], iter(script)

    def handler(request):
        seen.append(request.content)
        status, body, headers = next(it)
        return httpx.Response(status, json=body, headers=headers)

    return p.JudgeClient(judge, 30, httpx.MockTransport(handler)), seen


def _run(post_impl, judge, script):
    p.JudgeClient.post = post_impl
    client, seen = _client(judge, script)
    try:
        res = client.post_with_retry(MSGS, 0.3, 2048)
        err = None
    except p.RunInterrupted as e:
        res, err = None, str(e)
    if res:
        res = {k: v for k, v in res.items() if k != "latency_s"}  # wall-clock differs by construction
    return seen, res, err


@pytest.mark.parametrize("script", [[OK], [R429, OK], [R429, R429, OK], [R400], [R429, R429, R429, R429]],
                         ids=["ok", "429-then-ok", "two-429s-then-ok", "400", "429-exhausted"])
def test_same_payloads_results_and_retries(pacer, script):
    mod, orig_post, _, _ = pacer
    base = _run(orig_post, API, script)
    paced = _run(mod.paced_post, API, script)
    assert paced[0] == base[0]  # identical request bodies, and the same number of requests (retries unchanged)
    assert paced[1] == base[1]  # identical observed result (content, usage, status, headers, finish_reason)
    assert paced[2] == base[2]  # identical interruption (400 not retried; 429 retried the same number of times)


def test_parsing_functions_are_not_replaced(pacer):
    _, _, _, orig_parse = pacer
    assert p.parse_for is orig_parse
    assert p.parse_for("tc_decomposed", OK[1]["choices"][0]["message"]["content"])[0]["score"] == 1.0


def test_local_judge_passes_through_without_counting(pacer):
    mod, orig_post, _, _ = pacer
    before = mod.state["count"]
    assert _run(mod.paced_post, LOCAL, [OK]) == _run(orig_post, LOCAL, [OK])
    assert mod.state["count"] == before


def test_each_api_request_is_counted_and_the_day_cap_stops_before_sending(pacer):
    mod, _, _, _ = pacer
    before = mod.state["count"]
    seen, _, _ = _run(mod.paced_post, API, [R429, OK])
    assert mod.state["count"] == before + len(seen) == before + 2
    mod.state["count"] = mod.DAY_CAP
    seen, res, err = _run(mod.paced_post, API, [OK])
    assert seen == [] and res is None and "daily cap reached" in err


def test_plan_filter_removes_only_keys_with_two_400s(pacer):
    mod, _, orig_plan, _ = pacer
    loaded = p.load_all(p.Paths(V3))
    full = [p.key_str(k) for k in orig_plan(loaded["turns"], loaded["cfg"], ["api"])]
    kept = [p.key_str(k) for k in mod.plan_without_double_400(loaded["turns"], loaded["cfg"], ["api"])]
    assert set(full) - set(kept) == mod.SKIP & set(full)
    assert [k for k in full if k not in mod.SKIP] == kept  # order unchanged
