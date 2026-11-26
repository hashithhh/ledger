"""Pure logic of scripts/k8s/chaos_sigkill.py (O4b) and the fake judge's process mode."""

import json
import random
import runpy
import time
import urllib.request
from pathlib import Path

from ledger.bench import fake_judge_server

ROOT = Path(__file__).resolve().parents[1]
o4b = runpy.run_path(str(ROOT / "scripts/k8s/chaos_sigkill.py"))
confirmed, counted_kills, verdict = o4b["confirmed"], o4b["counted_kills"], o4b["verdict"]
interrupted_outcomes, pick_victim, summarize = (
    o4b["interrupted_outcomes"],
    o4b["pick_victim"],
    o4b["summarize"],
)
FULL, SMOKE = o4b["FULL"], o4b["SMOKE"]


def kill(jobs=(7,), before=0, after=1, code=137):
    return {"victim_jobs": list(jobs), "restarts_before": before, "restarts_after": after, "exit_code": code}


def sql(turns=600, states=(("done", 600),), unscored=0, dups=()):
    return {
        "turns": [[turns]],
        "job_states": [list(s) for s in states],
        "attempts": [[1, 560], [2, 40]],
        "dup_version_groups": [[n] for n in dups],
        "dup_scorer_groups": [[n] for n in dups],
        "score_rows": [[600]],
        "done_unscored": [[unscored]],
        "dead_reasons": [],
    }


KILLS = [kill(jobs=(i,)) for i in range(40)]


def test_a_kill_counts_only_when_the_container_restarted_with_sigkill():
    assert confirmed(kill())
    assert not confirmed(kill(after=0))  # no restart seen
    assert not confirmed(kill(code=143))  # SIGTERM exit: the graceful path, not what O4b tests
    assert not confirmed(kill(code=None))
    assert not confirmed({"victim_jobs": [1], "exit_code": 137})  # restart counts missing
    assert counted_kills([kill(), kill(jobs=()), kill(code=0)]) == 1  # a lease is required too


def test_pass_needs_every_precondition_and_zero_loss():
    s = summarize(sql(), scorers=1)
    assert s["lost"] == 0
    assert verdict(s, KILLS, reclaimed=20, drained=True, req=FULL)["result"] == "PASS"


def test_too_few_reclaims_is_incomplete_not_pass():
    """O4's gap: kills that never exercise the lease-expiry path give no verdict."""
    s = summarize(sql(), scorers=1)
    assert verdict(s, KILLS, reclaimed=19, drained=True, req=FULL)["result"] == "INCOMPLETE"
    assert verdict(s, KILLS[:39], reclaimed=40, drained=True, req=FULL)["result"] == "INCOMPLETE"
    few_turns = summarize(sql(turns=599, states=(("done", 599),)), scorers=1)
    assert verdict(few_turns, KILLS, reclaimed=40, drained=True, req=FULL)["result"] == "INCOMPLETE"


def test_loss_double_scoring_unscored_or_no_drain_fail():
    ok = dict(kills=KILLS, reclaimed=20, drained=True, req=FULL)
    lost = summarize(sql(states=(("done", 598), ("running", 2))), scorers=1)
    assert lost["lost"] == 2 and verdict(lost, **ok)["result"] == "FAIL"
    assert verdict(summarize(sql(dups=(2,)), scorers=1), **ok)["result"] == "FAIL"
    assert verdict(summarize(sql(unscored=1), scorers=1), **ok)["result"] == "FAIL"
    assert verdict(summarize(sql(), scorers=1), **{**ok, "drained": False})["result"] == "FAIL"


def test_smoke_requirements_are_smaller_and_the_full_ones_match_the_preregistration():
    assert FULL == {"kills": 40, "min_turns": 600, "min_reclaimed": 20}
    assert all(SMOKE[k] < FULL[k] for k in FULL)


def test_interrupted_jobs_are_reported_by_how_they_ended():
    kills = [kill(jobs=(1, 2)), kill(jobs=(3,)), kill(jobs=(4,), code=143)]  # job 4: kill not confirmed
    out = interrupted_outcomes(kills, [[1, "done", 2], [2, "done", 1], [3, "dead", 5], [4, "done", 2]])
    assert out == {"interrupted_jobs": 3, "ended": {"done, attempts >= 2": 1, "done, attempts 1": 1,
                                                    "dead, attempts >= 2": 1}}  # fmt: skip
    assert interrupted_outcomes([kill(jobs=(9,))], [])["ended"] == {"missing, attempts 0": 1}


def test_victim_is_a_running_pod_that_holds_a_lease():
    rng = random.Random(1)
    leases = {"w-a": [1], "w-b": [], "w-c": [2, 3]}
    assert {pick_victim(leases, ["w-a", "w-b", "w-c"], rng) for _ in range(50)} == {"w-a", "w-c"}
    assert pick_victim(leases, ["w-b"], rng) is None  # running but no lease
    assert pick_victim({"w-x": [5]}, ["w-a"], rng) is None  # lease holder not Running


def test_fake_judge_process_mode_serves_on_the_given_host_and_delays_each_call():
    s = fake_judge_server.start_judge_server(fake_judge_server.reply, (0.2, 0.2), 0, "127.0.0.1", 0)
    try:
        body = json.dumps(
            {"model": "fake-judge", "messages": [{"role": "user", "content": "FAKE_SCORE=0.5"}]}
        )
        req = urllib.request.Request(
            f"http://127.0.0.1:{s.server.server_port}/v1/chat/completions",
            data=body.encode(),
            headers={"Content-Type": "application/json"},
        )
        t0 = time.monotonic()
        with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310 - local test server
            reply = json.loads(r.read())
        assert time.monotonic() - t0 >= 0.19
        assert json.loads(reply["choices"][0]["message"]["content"])["score"] == 0.5
    finally:
        s.stop()


def test_fake_judge_main_rejects_a_bad_delay_range():
    import pytest

    with pytest.raises(SystemExit):
        fake_judge_server.main(["--delay-min", "3", "--delay-max", "2"])
