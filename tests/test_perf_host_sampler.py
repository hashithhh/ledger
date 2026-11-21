"""Encoded-script controls and fake host traces; no PowerShell or Windows counters in CI.

The traces exercise the real host parser/reader. Source assertions pin the matching
PowerShell lifecycle controls, without pretending to execute that language in Python.
Windows runtime behavior and timing require the owner's host-smoke acceptance.
"""

import base64
import json
import re

from test_perf_host_smoke import ROW

from ledger.perf_loop import HOST_INSTANCE_REFRESH_S, HOST_KEYS, LoopReader, host_loop_argv, parse_host_line


def script():
    return base64.b64decode(host_loop_argv(r"C:\MODEL\OLLAMA.EXE")[4]).decode("utf-16-le")


def engine(identity="c:\\model\\ollama.exe", value=12.0, *, is_ollama=True):
    return {"identity": identity, "engine": "Compute_0", "utilization_pct": value, "is_ollama": is_ollama}


def fake_host_trace(engine_rows):
    """Scripted fake host JSON, not an alternate implementation of its counter manager."""
    now = [0.0]
    reader = LoopReader(
        "host",
        host_loop_argv(r"C:\MODEL\OLLAMA.EXE"),
        parse_host_line,
        max_gap_s=3.0,
        startup_s=15.0,
        clock=lambda: now[0],
    ).start(spawn=False)
    for n, engines in enumerate(engine_rows, 1):
        now[0] = float(n)
        row = ROW | {
            "engines": engines,
            "process_identities": sorted({e["identity"] for e in engines}),
        }
        assert set(row) == HOST_KEYS
        reader.feed(json.dumps(row), now[0])
        assert reader.check() is None
    return reader.snapshot()


def test_vanished_instance_is_disposed_and_skipped_without_failing_the_host_row():
    source = script()
    # Per-instance read failure retires only that counter, then continues the loop.
    assert re.search(
        r"try \{ \$value = \$entry.Counter.NextValue\(\) \}\s*"
        r"catch \[System.InvalidOperationException\] \{.*?"
        r"\$entry.Counter.Dispose\(\).*?\$gpuCounters.Remove\(\$name\).*?continue",
        source,
        re.S,
    )
    # A separate disappearance detected during enumeration also disposes the object.
    assert re.search(
        r"if \(-not \$present.ContainsKey\(\$name\)\) \{\s*"
        r"\$gpuCounters\[\$name\].Counter.Dispose\(\)\s*\$gpuCounters.Remove\(\$name\)",
        source,
    )
    live, vanished = engine(), engine("unresolved-pid:77", is_ollama=False)
    samples = fake_host_trace([[live, vanished], [live], [live]])
    assert len(samples[0].engines) == 2 and len(samples[1].engines) == 1
    assert all(s.counters_readable for s in samples)
    assert samples[1].engines[0].identity == live["identity"]


def test_new_counter_priming_zero_is_excluded_but_later_real_zero_is_kept():
    source = script()
    prime = "if (-not $entry.Primed) { $entry.Primed = $true; continue }"
    assert prime in source
    assert source.index("$value = $entry.Counter.NextValue()") < source.index(prime)
    assert source.index(prime) < source.index("$sum = $engines[$key].utilization_pct")
    assert "if ($cpuPrimed) { $row.cpu_utilization_pct = [double]$cpuValue }" in source
    assert "else { $cpuPrimed = $true; $warming = $true }" in source
    assert "if (-not $warming -or $null -ne $row.error)" in source
    # New GPU counter in an already-running host: first read absent, second busy, third truly idle.
    samples = fake_host_trace([[], [engine(value=75.0)], [engine(value=0.0)]])
    assert samples[0].engines == ()
    assert samples[1].engines[0].utilization_pct == 75.0
    assert samples[2].engines[0].utilization_pct == 0.0


def test_instance_enumeration_uses_five_second_deadlines_and_reuses_counters():
    source = script()
    interval = float(re.search(r"\$InstanceRefreshSeconds = ([0-9.]+)", source)[1])
    assert interval == HOST_INSTANCE_REFRESH_S == 5.0
    assert "if ($iterationStarted -ge $nextEnumerationAt)" in source
    assert source.count("$gpuCategory.GetInstanceNames()") == 1
    assert "if (-not $gpuCounters.ContainsKey($name))" in source
    assert "([math]::Floor($iterationStarted / $InstanceRefreshSeconds) + 1)" in source
    # Fake trace: discovery at t=5, first read omitted there, first usable value at t=6.
    samples = fake_host_trace([[], [], [], [], [], [engine(value=80.0)], [engine(value=81.0)]])
    assert all(not s.engines for s in samples[:5])
    assert samples[5].engines[0].utilization_pct == 80.0
    assert samples[6].engines[0].utilization_pct == 81.0


def test_process_snapshot_identity_and_pacing_controls_are_pinned():
    source = script()
    assert source.count("@(Get-Process)") == 1
    assert "Get-Process -Id" not in source and "Get-Counter" not in source
    assert "$processes[[int]$proc.Id] = $proc" in source
    assert "if (-not $paths.ContainsKey($procId))" in source
    assert "$paths[$procId] = $path" in source
    assert '$identity = "unresolved-pid:$procId"' in source
    assert "$rawPath.ToLowerInvariant()" in source and "$path -ieq $OllamaExe" in source
    assert "$remaining = 1.0 - ($timer.Elapsed.TotalSeconds - $iterationStarted)" in source
    assert "if ($remaining -gt 0) { Start-Sleep" in source
    samples = fake_host_trace([[engine(), engine("unresolved-pid:77", is_ollama=False)]])
    assert samples[0].process_identities == ("c:\\model\\ollama.exe", "unresolved-pid:77")
    assert samples[0].engines[0].is_ollama and not samples[0].engines[1].is_ollama


def test_hash_refresh_clears_old_identity_and_never_combines_with_counter_work():
    source = script()
    refresh = source.index("if ($settingsGuid -ne $row.power_scheme_guid -or $null -eq $settingsHash)")
    dump = source.index("$settings = (& powercfg /qh SCHEME_CURRENT)", refresh)
    assert source.index("$settingsGuid = $null", refresh) < dump
    assert source.index("$settingsHash = $null", refresh) < dump
    assert source.count("powercfg /qh SCHEME_CURRENT") == 1
    assert "if ($LASTEXITCODE -ne 0) { throw 'power settings export failed' }" in source
    assert "if ((Get-SchemeGuid) -ne $row.power_scheme_guid)" in source
    assert "$row.power_scheme_guid = Get-SchemeGuid" in source
    assert "$readCounters = $false" in source and "if ($readCounters)" in source
    assert re.search(r"\$warming = \$true\s*\} else \{\s*if \(\$iterationStarted", source)
    # A failed settings refresh is explicit null/error, not the last known hash.
    sample, raw = parse_host_line(
        json.dumps(
            ROW
            | {
                "power_settings_sha256": None,
                "counters_readable": False,
                "error": "power settings export failed",
            }
        ),
        1.0,
    )
    assert sample.power_settings_sha256 is None and not sample.counters_readable
    assert raw["error"] == "power settings export failed"
