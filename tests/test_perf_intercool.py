"""Amendment 6 (PROPOSED): wait for a cool, idle GPU before every monitored run.

L8 session 1 of 2026-11-26 (scratchpad/run9/l8-runs/L8-session1-20261126T071047995802Z): run 1
started at 37 C and was valid; run 2 started 170 s later at 42 C (> the registered 40 C) and was
excluded, because runs 1 and 2 ran back to back. The 40 C guard is unchanged; this only waits.
"""

from ledger.perf_runners import wait_for_cool_gpu


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_already_cool_waits_the_hold_then_returns():
    clock = Clock()
    out = wait_for_cool_gpu(lambda: 36.0, clock=clock, sleep=clock.sleep, threshold_c=38, hold_s=60, poll_s=5)
    assert out["reached"] is True
    assert 60 <= out["waited_s"] <= 65
    assert all(t <= 38 for _, t in out["series"])


def test_cools_down_from_run_one_heat_before_the_run_starts():
    clock = Clock()
    temps = iter([42, 41, 40, 39, 38, 38, 37] + [37] * 50)
    out = wait_for_cool_gpu(
        lambda: next(temps), clock=clock, sleep=clock.sleep, threshold_c=38, hold_s=20, poll_s=5
    )
    assert out["reached"] is True
    first_cool = next(i for i, (_, t) in enumerate(out["series"]) if t <= 38)
    assert out["series"][first_cool][0] >= 20  # it waited through 42 to 39 C first


def test_a_warm_reading_resets_the_hold():
    clock = Clock()
    temps = iter([37, 37, 39, 37, 37, 37, 37, 37] + [37] * 20)
    out = wait_for_cool_gpu(
        lambda: next(temps), clock=clock, sleep=clock.sleep, threshold_c=38, hold_s=15, poll_s=5
    )
    assert out["reached"] is True
    assert out["waited_s"] >= 30  # the 39 C sample restarted the 15 s hold


def test_never_cool_times_out_and_reports_it():
    clock = Clock()
    out = wait_for_cool_gpu(
        lambda: 45.0, clock=clock, sleep=clock.sleep, threshold_c=38, hold_s=60, poll_s=5, timeout_s=120
    )
    assert out["reached"] is False
    assert out["waited_s"] >= 120


def test_unreadable_temperature_never_counts_as_cool():
    clock = Clock()
    out = wait_for_cool_gpu(
        lambda: None, clock=clock, sleep=clock.sleep, threshold_c=38, hold_s=10, poll_s=5, timeout_s=30
    )
    assert out["reached"] is False
