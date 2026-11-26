"""Pre-run GPU cool wait (Amendment 6, PROPOSED): unload, then hold <= 38 C for 60 s, polled every 5 s.

A runner bound, not a registered guard: the 40 C start guard is unchanged. Fakes only; nothing here
spawns nvidia-smi or talks to Ollama.
"""

from __future__ import annotations

import subprocess

import pytest

from ledger.perf_preflight import TEMPERATURE_QUERY
from ledger.perf_protocol import (
    INTERCOOL_HOLD_S,
    INTERCOOL_MAX_S,
    INTERCOOL_POLL_S,
    INTERCOOL_TARGET_C,
    wait_gpu_cool,
)


class FakeGpu:
    """A virtual clock plus a temperature curve read through the wrapper's nvidia-smi query."""

    def __init__(self, curve, *, fail_at=()):
        self.now, self.curve, self.fail_at, self.reads, self.events = 0.0, curve, set(fail_at), 0, []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def runner(self, argv, *, timeout):
        assert argv == TEMPERATURE_QUERY and timeout > 0
        self.events.append("read")
        index, self.reads = self.reads, self.reads + 1
        if index in self.fail_at:
            return subprocess.CompletedProcess(argv, 9, "", "FAKE: no GPU")
        return subprocess.CompletedProcess(argv, 0, f"{self.curve(self.now)}\n", "")

    def unload(self) -> dict:
        self.events.append("unload")
        return {"http_status": 200, "done_reason": "unload", "error": None}

    def wait(self) -> dict:
        return wait_gpu_cool(runner=self.runner, clock=self.clock, sleep=self.sleep, unload=self.unload)


def test_the_bounds_are_the_ones_the_wrapper_used():
    assert TEMPERATURE_QUERY == ("nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits")
    assert (INTERCOOL_TARGET_C, INTERCOOL_HOLD_S, INTERCOOL_POLL_S, INTERCOOL_MAX_S) == (
        38,
        60.0,
        5.0,
        2700.0,
    )


def test_unloads_first_then_returns_after_a_60_s_hold_at_or_under_38_c():
    gpu = FakeGpu(lambda t: 45 if t < 20 else 38)
    record = gpu.wait()
    assert gpu.events[0] == "unload" and gpu.events.count("unload") == 1
    assert record["timed_out"] is False
    assert record["unload"] == {"http_status": 200, "done_reason": "unload", "error": None}
    # First reading at or under 38 C at t=20; held through t=80.
    assert record["waited_s"] == pytest.approx(80.0)
    assert record["series"][0] == [0.0, 45] and record["series"][-1] == [80.0, 38]
    assert [t for t, _ in record["series"]] == [5.0 * i for i in range(17)]
    assert (record["target_c"], record["hold_s"], record["poll_s"], record["max_s"]) == (
        38,
        60.0,
        5.0,
        2700.0,
    )
    assert record["ended_at"] - record["started_at"] == pytest.approx(record["waited_s"])


def test_a_reading_over_38_c_restarts_the_hold():
    gpu = FakeGpu(lambda t: 39 if t == 30 else 38)
    record = gpu.wait()
    assert record["timed_out"] is False
    assert record["waited_s"] == pytest.approx(95.0)  # Hold restarts at t=35, complete at t=95.


def test_an_unreadable_temperature_restarts_the_hold_and_is_recorded_as_null():
    gpu = FakeGpu(lambda t: 37, fail_at={2})
    record = gpu.wait()
    assert record["series"][2] == [10.0, None]
    assert record["waited_s"] == pytest.approx(75.0)  # Hold restarts at t=15.


@pytest.mark.parametrize("temperature", [39, 40])
def test_never_cooling_times_out_after_45_min(temperature):
    gpu = FakeGpu(lambda t: temperature)  # 40 C passes the registered guard; the wait wants 2 C margin.
    record = gpu.wait()
    assert record["timed_out"] is True
    assert INTERCOOL_MAX_S <= record["waited_s"] < INTERCOOL_MAX_S + INTERCOOL_POLL_S
    assert all(value == temperature for _, value in record["series"])


def test_a_runner_exception_is_an_unreadable_reading_not_a_crash():
    gpu = FakeGpu(lambda t: 37)
    calls = []

    def runner(argv, *, timeout):
        calls.append(argv)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(argv, timeout)
        return gpu.runner(argv, timeout=timeout)

    record = wait_gpu_cool(runner=runner, clock=gpu.clock, sleep=gpu.sleep, unload=gpu.unload)
    assert record["series"][0] == [0.0, None] and record["timed_out"] is False
