"""L7 worker-crash harness (vault 2.3/4.6): the harness itself, on a small real crash run.

The measured run (100 trials) is `python -m ledger.bench.l7`; its numbers go to docs/results-ledger.md.
Workers are real OS processes killed abruptly; Postgres is real; the judge is FAKE.
"""

import pytest
from conftest import admin_url

from ledger.bench import l7
from ledger.bench.fake_judge_server import start_fake_judge
from ledger.scorers.base import TurnView
from ledger.scorers.judge import JudgeClient, JudgeConfig
from ledger.scorers.llm import TaskCompletionScorer


def test_fake_judge_server_speaks_the_judge_protocol():
    server = start_fake_judge(delay_s=(0.0, 0.0))
    try:
        judge = JudgeClient(JudgeConfig(base_url=server.url, model="fake-judge", temperature=0.0))
        view = TurnView(
            turn_id="0" * 64, project_id=1, content_stored=True, input="FAKE q",
            output="FAKE_SCORE=0.7 FAKE a",
            retrieved_context=[], tool_calls=[], tool_calls_meta=[], tools_declared=[], agent_model=None,
            expected_min_steps=None, metadata={},
        )  # fmt: skip
        score = TaskCompletionScorer(judge).score(view)
    finally:
        server.stop()
    assert score.value == 0.7 and server.calls == 1


def test_the_spawned_process_is_the_worker_itself():
    """Popen.pid must be the worker's own pid, or the harness would kill a launcher (Windows venvs)."""
    import subprocess

    argv = l7.worker_argv()
    argv[-1] = argv[-1].replace("runpy.run_module('ledger.worker', run_name='__main__', alter_sys=True)",
                                "import os, ledger.worker; print(os.getpid())")  # fmt: skip
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True)
    out = proc.communicate(timeout=60)[0].strip()
    assert out == str(proc.pid)


def test_verdict_follows_the_vault_rule():
    assert l7.verdict(0, 0) == "PASS"
    assert l7.verdict(1, 0) == "FAIL" and l7.verdict(0, 1) == "FAIL"


@pytest.mark.slow
def test_a_small_real_crash_run_loses_nothing_and_double_scores_nothing():
    report = l7.run(admin_url(), trials=2, batch=6, workers=2, seed=7, keep_database=False)
    assert report["trials"] == 2 and len(report["per_trial"]) == 2
    assert (report["lost_total"], report["double_scored_total"]) == (0, 0)
    assert report["verdict"] == "PASS"
    assert report["kills"] == 2 and report["kills_mid_job"] >= 1
    assert report["kill_method"].startswith("Popen.kill")
    for t in report["per_trial"]:
        assert t["scored"] == 6 and t["dead_jobs"] == 0
    import psycopg

    with psycopg.connect(admin_url()) as conn:  # a test run cleans up after itself; a measured run keeps it
        assert (
            conn.execute(
                "SELECT count(*) FROM pg_database WHERE datname = %s", (report["database"],)
            ).fetchone()[0]
            == 0
        )
