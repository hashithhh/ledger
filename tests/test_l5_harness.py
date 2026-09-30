"""L5 / L5b harness (vault 4.5): does the gate catch 5 kinds of injected regressions, and does it
leave an unchanged agent alone? SYNTHETIC workload, seeded agent, DETERMINISTIC reference judge.

The harness drives the same gate logic as `ledger run` (ledger.cli.execute_run), in process.
"""

import pytest
from conftest import admin_url

from ledger.bench import l5
from ledger.examples.seeded_agent import REGRESSIONS


@pytest.mark.slow
def test_a_small_l5_and_l5b_run_reports_every_kind_and_every_run():
    report = l5.run(admin_url(), rate=0.05, k=1, l5b_runs=2, keep_database=False)
    assert report["suite"]["promoted_cases"] > 0
    assert set(report["suite"]["cases_by_root"]) <= set(REGRESSIONS)
    assert [r["kind"] for r in report["l5"]["runs"]] == list(REGRESSIONS)
    for r in report["l5"]["runs"]:
        assert r["state"] in {"passed", "regressed", "error"} and r["exit_code"] in {0, 1, 2}
        assert r["cases"] == report["suite"]["promoted_cases"]
    assert report["l5"]["caught"] == sum(r["state"] == "regressed" for r in report["l5"]["runs"])
    assert len(report["l5b"]["runs"]) == 2
    assert report["l5b"]["false_blocks"] == sum(r["state"] != "passed" for r in report["l5b"]["runs"])
    assert "DETERMINISTIC" in report["judge"] and "simulated" in report["suite"]["reviewer"]


def test_verdicts_follow_the_vault_rows():
    # L5: target 5/5; anything less means the gate is decorative
    assert l5.l5_verdict(5, 5) == "PASS"
    assert l5.l5_verdict(4, 5) == "FAIL (kill threshold < 5/5)"
    # L5b: target <= 5%, kill threshold > 20% (G3)
    assert l5.l5b_verdict(0, 20) == "PASS"
    assert l5.l5b_verdict(1, 20) == "PASS"  # 5% meets the target
    assert l5.l5b_verdict(2, 20) == "FAIL (above target)"  # 10%
    assert l5.l5b_verdict(4, 20) == "FAIL (above target)"  # 20% is not above the kill threshold
    assert l5.l5b_verdict(5, 20) == "FAIL (kill threshold > 20% fires: G3)"  # 25%
