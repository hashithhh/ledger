"""Gate 4 loop readers; fake and real child processes, CORRECTNESS ONLY. No nvidia-smi or GPU."""

import base64
import json
import queue
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from ledger.perf_contract import GuardParameters
from ledger.perf_gate import ResidencySample
from ledger.perf_loop import (
    GpuLineParser,
    LoopReader,
    PeriodicSampler,
    _popen,
    host_loop_argv,
    nvidia_loop_argv,
    parse_host_line,
    run_gpu_smoke,
)

HEADER = (
    "timestamp, pstate, clocks.current.sm [MHz], clocks.current.memory [MHz], power.draw [W], "
    "temperature.gpu, memory.used [MiB], memory.total [MiB], clocks_event_reasons.active, utilization.gpu [%]"
)


def row(second=0.0, memory=630):
    return (
        f"2026/10/17 01:50:{second:06.3f}, P8, 210 MHz, 405 MHz, 1.53 W, 34, {memory} MiB, 6141 MiB, "
        "0x0000000000000001, 2 %"
    )


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeProcess:
    """A child whose stdout yields queued lines; None ends the stream (process death)."""

    def __init__(self):
        self.lines, self.returncode = queue.Queue(), None
        self.stdout = self

    def __iter__(self):
        while (line := self.lines.get()) is not None:
            yield line

    def emit(self, line):
        self.lines.put(line + "\n")

    def die(self, code=1):
        self.returncode = code
        self.lines.put(None)

    def poll(self):
        return self.returncode

    def terminate(self):
        if self.returncode is None:
            self.die(-15)

    kill = terminate

    def wait(self, timeout=None):
        return self.returncode


def reader(clock, process, startup_s=10.0):
    spawned = []

    def popen(argv):
        spawned.append(argv)
        return process

    rules = GuardParameters()
    gpu = LoopReader(
        "gpu",
        nvidia_loop_argv(rules),
        GpuLineParser(),
        max_gap_s=rules.max_gpu_gap_s,
        startup_s=startup_s,
        clock=clock,
        popen=popen,
    )
    return gpu, spawned


def settle(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "reader thread did not catch up"
        time.sleep(0.01)


def test_one_long_running_loop_process_feeds_gate2_parser():
    clock, process = Clock(), FakeProcess()
    gpu, spawned = reader(clock, process)
    gpu.start()
    process.emit(HEADER)
    for i in range(4):
        clock.t = 100.0 + i * 0.25
        process.emit(row(i * 0.25))
        settle(lambda n=i + 1: len(gpu.samples) == n)
    assert len(spawned) == 1  # One process for the whole run, never one per sample.
    argv = spawned[0]
    assert argv[0] == "nvidia-smi" and "--loop-ms=250" in argv and "--format=csv" in argv
    assert "utilization.gpu" in argv[1] and gpu.check() is None
    assert [s.timestamp for s in gpu.samples] == [100.0, 100.25, 100.5, 100.75]  # Receipt clock.
    assert gpu.details[0].source_timestamp.startswith("2026/10/17")  # Wall time kept as text.
    gpu.stop()


def test_process_death_is_exit_2():
    clock, process = Clock(), FakeProcess()
    gpu, _ = reader(clock, process)
    gpu.start()
    process.emit(HEADER)
    process.emit(row())
    settle(lambda: len(gpu.samples) == 1)
    process.die(1)
    settle(lambda: gpu.failure is not None)
    assert gpu.check() == "gpu_exited"


def test_stalled_process_is_exit_2_not_a_silent_gap():
    clock, process = Clock(), FakeProcess()
    gpu, _ = reader(clock, process)
    gpu.start()
    process.emit(HEADER)
    process.emit(row())
    settle(lambda: len(gpu.samples) == 1)
    clock.t += GuardParameters().max_gpu_gap_s  # Exactly the registered maximum is not yet a stall.
    assert gpu.check() is None
    clock.t += 0.01
    assert gpu.check() == "gpu_stalled"
    process.emit(row(5))  # A later row cannot clear a latched stall.
    settle(lambda: len(gpu.samples) == 2)
    assert gpu.check() == "gpu_stalled"
    gpu.stop()


@pytest.mark.parametrize("header_only", [False, True])
def test_silent_process_is_exit_2(header_only):
    clock, process = Clock(), FakeProcess()
    gpu, _ = reader(clock, process, startup_s=10.0)
    gpu.start()
    if header_only:  # A header without rows is still silence.
        process.emit(HEADER)
        settle(lambda: gpu.parse_line.header is not None)
    clock.t += 10.0
    assert gpu.check() is None
    clock.t += 0.01
    assert gpu.check() == "gpu_silent"
    gpu.stop()


def test_unreadable_row_and_start_failure_are_exit_2():
    clock, process = Clock(), FakeProcess()
    gpu, _ = reader(clock, process)
    gpu.start()
    process.emit("2026/10/17 01:50:00.000, P8")  # Row before any header.
    settle(lambda: gpu.failure is not None)
    assert gpu.check() == "gpu_unreadable"
    gpu.stop()

    def missing(argv):
        raise FileNotFoundError("nvidia-smi")

    broken = LoopReader("gpu", ("nvidia-smi",), GpuLineParser(), max_gap_s=2, startup_s=10, popen=missing)
    assert broken.start().check() == "gpu_start_failed"


def test_missing_gpu_field_stays_none_for_the_core_to_reject():
    parser = GpuLineParser()
    assert parser(HEADER, 1.0) is None
    sample, reading = parser(row().replace("630 MiB", "N/A"), 1.5)
    assert sample.memory_used_mib is None and "memory_used_mib_unreadable" in reading.issues


def _child(code):
    return (sys.executable, "-c", code)


def test_real_child_process_pipe_eof_and_stall():
    """A real OS process and pipe (python, not nvidia-smi): EOF and a stall each latch exit 2."""
    text = json.dumps("\n".join([HEADER, row(0), row(0.25)]))
    exiting = LoopReader(
        "gpu", _child(f"print({text}, flush=True)"), GpuLineParser(), max_gap_s=5, startup_s=30
    ).start()
    settle(lambda: exiting.failure is not None, timeout=30)
    assert len(exiting.samples) == 2 and exiting.check() == "gpu_exited"

    stalling = LoopReader(
        "gpu",
        _child(f"import time; print({text}, flush=True); time.sleep(60)"),
        GpuLineParser(),
        max_gap_s=0.3,
        startup_s=30,
    ).start()
    try:
        settle(lambda: len(stalling.samples) == 2, timeout=30)
        time.sleep(0.5)
        assert stalling.check() == "gpu_stalled"
    finally:
        stalling.stop()
    assert stalling.process.poll() is not None  # stop() terminates the child.


def host_line(**changes):
    raw = {
        "captured_at": "2026-10-17T01:50:00.0000000+05:30",
        "ac_online": True,
        "power_scheme_guid": "7d643745-3b0c-497d-b3cc-c8720ea1d3f9",
        "power_settings_sha256": "c" * 64,
        "free_ram_gib": 4.2,
        "process_identities": ["c:\\synthetic\\ollama.exe"],
        "engines": [
            {
                "identity": "c:\\synthetic\\ollama.exe",
                "engine": "3D",
                "utilization_pct": 1.0,
                "is_ollama": True,
            }
        ],
        "counters_readable": True,
        "cpu_utilization_pct": 3.0,
        "error": None,
    }
    return json.dumps(raw | changes)


def test_host_lines_keep_unreadable_channels_visible():
    sample, _ = parse_host_line(host_line(), 7.0)
    assert sample.timestamp == 7.0 and sample.ac_online is True and sample.engines[0].is_ollama is True
    errored, _ = parse_host_line(host_line(error="Get-Counter failed"), 8.0)
    assert errored.counters_readable is False  # Never a silent pass.
    host = LoopReader("host", ("powershell.exe",), parse_host_line, max_gap_s=3, startup_s=10)
    host.start(spawn=False)
    host.feed(json.dumps({"unexpected": 1}), 9.0)
    assert host.check() == "host_unreadable"


def test_host_loop_is_one_encoded_powershell_process():
    argv = host_loop_argv("C:\\Program Files\\O'llama\\ollama.exe")
    assert argv[:4] == ("powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand")
    script = base64.b64decode(argv[4]).decode("utf-16-le")
    assert script.startswith("$OllamaExe = 'C:\\Program Files\\O''llama\\ollama.exe'")
    assert "while ($true)" in script and "[Console]::Out.Flush()" in script
    assert "Get-Counter" not in script and "Get-Process -Id" not in script
    assert script.count("@(Get-Process)") == 1
    assert "[System.Diagnostics.PerformanceCounter]::new" in script
    assert "$InstanceRefreshSeconds = 5.0" in script


class Capture:
    def __init__(self, t):
        self.t = t

    def as_sample(self):
        return ResidencySample(self.t, "ollama-ps-text/v1:100% GPU", "ollama-ps-text/v1:3.9 GB")


def residency(clock, capture, period_s=1.0):
    return PeriodicSampler("residency", capture, period_s=period_s, max_gap_s=3, startup_s=10, clock=clock)


def test_residency_sampler_death_stall_and_silence_are_exit_2():
    clock = Clock()
    silent = residency(clock, lambda: Capture(clock.t)).start(spawn=False)
    clock.t += 10.01
    assert silent.check() == "residency_silent"

    stalled = residency(clock, lambda: Capture(clock.t)).start(spawn=False)
    stalled.capture_once()
    clock.t += 3.01
    assert stalled.check() == "residency_stalled"

    def crash():
        raise RuntimeError("SYNTHETIC ollama ps crash")

    died = residency(clock, crash, period_s=0.01).start()
    settle(lambda: not died._thread.is_alive())
    assert died.check() == "residency_died"


def test_samples_with_unordered_receipt_times_latch_exit_2():
    gpu = LoopReader("gpu", ("nvidia-smi",), GpuLineParser(), max_gap_s=2, startup_s=10, clock=Clock())
    gpu.start(spawn=False)
    gpu.feed(HEADER, 1.0)
    gpu.feed(row(0), 1.0)
    gpu.feed(row(0.25), 1.0)  # Same receipt time: never silently reordered.
    assert gpu.check(1.1) == "gpu_clock_unordered"


SOURCE_BASE = datetime(2026, 10, 17, 1, 50, 0)


def row_at(source_s):
    stamp = (SOURCE_BASE + timedelta(seconds=source_s)).strftime("%Y/%m/%d %H:%M:%S.%f")[:-3]
    return f"{stamp}, P8, 210 MHz, 405 MHz, 1.53 W, 34, 630 MiB, 6141 MiB, 0x0000000000000001, 2 %"


def virtual_smoke(deliveries, seconds=60.0):
    """deliveries: (receipt_time, source_time) per row, on virtual time; no process."""
    clock, rules = Clock(0.0), GuardParameters()
    gpu = LoopReader(
        "gpu",
        nvidia_loop_argv(rules),
        GpuLineParser(),
        max_gap_s=rules.max_gpu_gap_s,
        startup_s=15,
        clock=clock,
    )
    pending = sorted(deliveries)

    def sleep(dt):
        end = clock.t + dt
        while pending and pending[0][0] <= end:
            receipt, source = pending.pop(0)
            clock.t = receipt
            if gpu.parse_line.header is None:
                gpu.feed(HEADER, receipt - 1e-6)
            gpu.feed(row_at(source), receipt)
        clock.t = end

    return run_gpu_smoke(seconds, rules, reader=gpu, spawn=False, clock=clock, sleep=sleep)


def test_smoke_reports_ok_for_a_steady_loop():
    report = virtual_smoke([(0.5 + 0.25 * i, 0.25 * i) for i in range(238)])
    assert report["verdict"] == "OK" and report["exit_code"] == 0 and report["samples"] == 238
    assert report["max_receipt_gap_s"] == pytest.approx(0.25) and report["failure"] is None


def test_smoke_stall_is_exit_2():
    report = virtual_smoke([(0.5 + 0.25 * i, 0.25 * i) for i in range(80)])  # Stops after 20 s.
    assert report["verdict"] == "STALL" and report["exit_code"] == 2 and report["failure"] == "gpu_stalled"
    before = [(0.5 + 0.25 * i, 0.25 * i) for i in range(80)]
    after = [(25.5 + 0.25 * i, 25 + 0.25 * i) for i in range(100)]
    paused = virtual_smoke(before + after)  # nvidia-smi itself paused: its own timestamps jump too.
    assert paused["verdict"] == "STALL" and paused["max_source_gap_s"] == pytest.approx(5.25)


def test_smoke_tells_a_block_buffered_pipe_from_a_real_stall():
    # Rows produced every 250 ms (nvidia-smi's own timestamps) but delivered in 10 s bursts.
    rows = [(10.0 * (1 + int(0.25 * i // 10)) + 0.001 * (i % 40), 0.25 * i) for i in range(200)]
    report = virtual_smoke(rows)
    assert report["verdict"] == "BUFFERED_DELIVERY" and report["exit_code"] == 2
    assert report["buffered_gaps"] >= 4 and report["max_source_gap_s"] == pytest.approx(0.25)


CHILD = (
    "import datetime, sys, time\n"
    "period, flush, n = float(sys.argv[1]), sys.argv[2] == 'flush', int(sys.argv[3])\n"
    f"print({HEADER!r}, flush=flush)\n"
    "for _ in range(n):\n"
    "    stamp = datetime.datetime.now().strftime('%Y/%m/%d %H:%M:%S.%f')[:-3]\n"
    "    print(stamp + ', P8, 210 MHz, 405 MHz, 1.53 W, 34, 630 MiB, 6141 MiB, 0x0000000000000001, 2 %',"
    " flush=flush)\n"
    "    time.sleep(period)\n"
    "time.sleep(60)\n"
)


def child_popen(period, mode, n):
    return lambda argv: _popen((sys.executable, "-c", CHILD, str(period), mode, str(n)))


SCALED = replace(
    GuardParameters(), gpu_period_s=0.05, max_gpu_gap_s=0.6
)  # Test scale, not registered values.


def test_real_child_flushing_each_row_is_ok():
    report = run_gpu_smoke(2.0, SCALED, popen=child_popen(0.05, "flush", 200))
    assert report["verdict"] == "OK" and report["samples"] >= 10, report


def test_real_block_buffered_child_is_diagnosed_not_scored():
    """A real Windows pipe: python block-buffers stdout (8 KiB), as an unflushed nvidia-smi might."""
    report = run_gpu_smoke(7.0, SCALED, popen=child_popen(0.03, "noflush", 400))
    assert report["verdict"] == "BUFFERED_DELIVERY" and report["exit_code"] == 2, report
