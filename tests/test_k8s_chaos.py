"""Counting logic of scripts/k8s/chaos.py (O4): lost, double-scored, done-unscored, verdict."""

import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
chaos = runpy.run_path(str(ROOT / "scripts/k8s/chaos.py"))
summarize, verdict, kills_with_backlog = chaos["summarize"], chaos["verdict"], chaos["kills_with_backlog"]


def sql(turns=1000, states=(("done", 2000),), dups=(), pairs=(), unscored=0, dead=(), rows=2000):
    return {
        "turns": [[turns]],
        "job_states": [list(s) for s in states],
        "attempts": [[1, 2000]],
        "dup_version_groups": [[n] for n in dups],
        "dup_scorer_groups": [[n] for n in pairs],
        "score_rows": [[rows]],
        "done_unscored": [[unscored]],
        "dead_reasons": [list(d) for d in dead],
    }


KILLS = [{"backlog": 10}] * 40


def test_all_done_is_zero_lost():
    s = summarize(sql())
    assert (s["lost"], s["missing_jobs"], s["not_terminal"], s["double_scored"]) == (0, 0, 0, 0)
    assert verdict(s, KILLS)["result"] == "PASS"


def test_dead_letters_are_not_lost_but_reported():
    s = summarize(sql(states=(("done", 1990), ("dead", 10)), dead=(("RuntimeError: x", 10),)))
    assert s["lost"] == 0 and s["dead"] == 10 and s["dead_reasons"] == {"RuntimeError: x": 10}
    assert verdict(s, KILLS)["result"] == "PASS"


def test_queued_running_and_missing_jobs_are_lost():
    s = summarize(sql(states=(("done", 1990), ("queued", 3), ("running", 2))))
    assert s["not_terminal"] == 5 and s["missing_jobs"] == 5 and s["lost"] == 10
    assert verdict(s, KILLS)["result"] == "FAIL"


def test_duplicate_score_rows_count_beyond_one():
    s = summarize(sql(dups=(2, 3)))
    assert s["double_scored"] == 3
    assert verdict(s, KILLS)["result"] == "FAIL"


def test_done_without_score_fails():
    s = summarize(sql(unscored=1))
    assert verdict(s, KILLS)["result"] == "FAIL"


def test_too_few_kills_or_turns_is_incomplete_not_pass():
    s = summarize(sql())
    assert verdict(s, [{"backlog": 5}] * 39)["result"] == "INCOMPLETE"
    assert verdict(summarize(sql(turns=999, states=(("done", 1998),))), KILLS)["result"] == "INCOMPLETE"


def test_kills_on_an_empty_or_unknown_backlog_do_not_count():
    kills = [{"backlog": 0}, {"backlog": None}, {"backlog": 1}, {}]
    assert kills_with_backlog(kills) == 1


def test_kills_with_lease_counts_only_victims_holding_a_job():
    kills_with_lease = chaos["kills_with_lease"]
    assert kills_with_lease([{"victim_leases": 0}, {"victim_leases": 2}, {"victim_leases": None}, {}]) == 1
