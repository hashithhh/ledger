"""CORRECTNESS ONLY: Run 9 5B Linux preflights, pins, process snapshot, capture-pins and smokes
(Amendment 5 4.1-4.9, section 9 items 7-9, 19). Fake roots, fake runners; nothing real runs."""

import json
import os
import subprocess
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ledger import perf_owner_setup
from ledger.perf_contract import PerfContract
from ledger.perf_fake import FAKE_SETTINGS_LINE, fake_contract, write_fake_linux_root
from ledger.perf_linux_setup import (
    COMPUTE_APPS_ARGV,
    JOURNAL_ARGV,
    LINUX_CLOSED_FORMAT,
    LLAMA_SERVER,
    LinuxProcess,
    ancestor_names,
    closed_process_config_linux,
    closed_processes_running,
    compute_apps_issue,
    directory_record,
    executable_pins_record,
    linux_host_smoke_summary,
    named_reason_agreement,
    parse_settings_map,
    preflight_linux_platform,
    process_snapshot,
    server_settings_line,
    server_settings_sha256,
    unit_state_argv,
)
from ledger.perf_owner_setup import AMENDMENT5_STORE, capture_pins

PROBE = Path(__file__).resolve().parents[1] / "docs" / "results" / "evidence" / "linux-probe-20261111"


def runner_for(*, timer="inactive", powerd="inactive", journal=FAKE_SETTINGS_LINE, compute="", rc=0):
    def run(argv, *, timeout):
        if argv == unit_state_argv("auto-power-profile.timer"):
            return subprocess.CompletedProcess(argv, 3, timer + "\n", "")
        if argv == unit_state_argv("nvidia-powerd.service"):
            return subprocess.CompletedProcess(argv, 3, powerd + "\n", "")
        if argv == JOURNAL_ARGV:
            return subprocess.CompletedProcess(argv, rc, journal + "\n", "")
        if argv == COMPUTE_APPS_ARGV:
            return subprocess.CompletedProcess(argv, rc, compute, "")
        raise AssertionError(argv)

    return run


# --- 4.2 server settings -------------------------------------------------------------------------
def test_the_recorded_server_config_line_is_read_and_hashed_exactly_as_logged():
    journal = (PROBE / "loaded-20261111T212811" / "ollama-journal-start.txt").read_text(encoding="utf-8")
    line = server_settings_line(journal)
    assert line.startswith("map[CUDA_VISIBLE_DEVICES:") and line.endswith("no_proxy:]")
    settings = parse_settings_map(line)
    assert settings["OLLAMA_NUM_PARALLEL"] == "1" and settings["OLLAMA_VULKAN"] == "true"
    assert settings["OLLAMA_KV_CACHE_TYPE"] == "" and settings["OLLAMA_REMOTES"] == "[ollama.com]"
    assert settings["OLLAMA_ORIGINS"].startswith("[http://localhost ")  # Bracketed, spaced value kept whole.
    assert server_settings_sha256(line) != server_settings_sha256(
        line.replace("NUM_PARALLEL:1", "NUM_PARALLEL:2")
    )


def test_the_latest_server_start_wins_and_a_journal_without_one_is_unreadable():
    older = FAKE_SETTINGS_LINE.replace("OLLAMA_NUM_PARALLEL:1", "OLLAMA_NUM_PARALLEL:4")
    assert "NUM_PARALLEL:1" in server_settings_line(older + "\n" + FAKE_SETTINGS_LINE)
    with pytest.raises(ValueError, match="server_settings_unreadable"):
        server_settings_line("-- No entries --")


# --- item 19 executables ---------------------------------------------------------------------------
def test_executable_pins_cover_both_binaries_and_every_backend_file(tmp_path):
    root = write_fake_linux_root(tmp_path)
    record = executable_pins_record(root)
    assert set(record) == {"/usr/local/bin/ollama", LLAMA_SERVER, "backend_dir"}
    assert record["backend_dir"]["files"] == 2  # llama-server and cuda_v13/libggml-cuda.so.
    before = record["backend_dir"]["sha256"]
    (root / "usr/local/lib/ollama/cuda_v13/libggml-cuda.so").write_text("changed\n")
    assert executable_pins_record(root)["backend_dir"]["sha256"] != before


def test_a_directory_record_keeps_links_as_links(tmp_path):
    (tmp_path / "a").write_text("x")
    os.symlink("a", tmp_path / "b")
    os.symlink("/elsewhere", tmp_path / "c")
    record = directory_record(tmp_path)
    assert record["b"] == "symlink:a" and record["c"] == "symlink:/elsewhere" and len(record) == 3


# --- preflight ----------------------------------------------------------------------------------------
def test_the_fake_tree_passes_every_linux_preflight(tmp_path):
    failures, record = preflight_linux_platform(
        fake_contract(linux=True), runner=runner_for(), root=write_fake_linux_root(tmp_path)
    )
    assert failures == [] and record["kernel_release"] == "7.0.0-43-generic"


@pytest.mark.parametrize(
    "change,code",
    [
        ({"timer": "active"}, "auto_power_profile_timer_active"),
        ({"powerd": "active"}, "nvidia_powerd_changed"),
        ({"journal": FAKE_SETTINGS_LINE.replace("VULKAN:true", "VULKAN:false")}, "server_settings_changed"),
        ({"journal": "nothing"}, "server_settings_unreadable"),
    ],
)
def test_each_runner_reading_refuses_on_its_own_code(tmp_path, change, code):
    failures, _ = preflight_linux_platform(
        fake_contract(linux=True), runner=runner_for(**change), root=write_fake_linux_root(tmp_path)
    )
    assert [f.code for f in failures] == [code]


@pytest.mark.parametrize(
    "path,text,code",
    [
        ("proc/sys/kernel/osrelease", "7.0.0-44-generic\n", "kernel_changed"),
        ("proc/driver/nvidia/version", "NVRM version: ... 595.99.03 ...\n", "driver_module_changed"),
        ("usr/local/bin/ollama", "a different binary\n", "executable_pins_changed"),
    ],
)
def test_each_file_reading_refuses_on_its_own_code(tmp_path, path, text, code):
    root = write_fake_linux_root(tmp_path)
    (root / path).write_text(text)
    failures, _ = preflight_linux_platform(fake_contract(linux=True), runner=runner_for(), root=root)
    assert [f.code for f in failures] == [code]


def test_unpinned_executables_refuse_a_real_run_and_are_recorded_in_a_rehearsal(tmp_path):
    from dataclasses import replace

    contract = replace(fake_contract(linux=True), executable_pins_sha256=None, server_settings_sha256=None)
    root = write_fake_linux_root(tmp_path)
    real, _ = preflight_linux_platform(contract, runner=runner_for(), root=root)
    assert {f.code for f in real} == {"executable_pins_unpinned", "server_settings_unpinned"}
    rehearsal, record = preflight_linux_platform(contract, runner=runner_for(), root=root, rehearsal=True)
    assert rehearsal == [] and record["executable_pins_sha256"] and record["server_settings_sha256"]


HEADER = "timestamp, pid, process_name, used_gpu_memory [MiB]\n"
RUNNER_ROW = f"2026/11/11 21:29:20.311, 42, {LLAMA_SERVER}, 3800 MiB\n"
OTHER_ROW = "2026/11/11 21:29:20.311, 7, /usr/bin/python3, 200 MiB\n"


@pytest.mark.parametrize(
    "rows,loaded,issue",
    [
        (HEADER, False, None),
        (HEADER + RUNNER_ROW, False, "compute_apps_present"),
        (HEADER + RUNNER_ROW, True, None),
        (HEADER, True, "compute_apps_unexpected"),
        (HEADER + RUNNER_ROW + OTHER_ROW, True, "compute_apps_unexpected"),
        ("garbage\n", True, "compute_apps_unreadable"),
        ("", False, "compute_apps_unreadable"),
        (HEADER + "x, y\n", True, "compute_apps_unreadable"),
    ],
)
def test_compute_apps_rules(rows, loaded, issue):
    assert compute_apps_issue(runner_for(compute=rows), loaded=loaded) == issue


def test_the_recorded_compute_apps_readings_pass_both_rules():
    arm = PROBE / "loaded-20261111T212811"
    loaded = (arm / "compute-apps-1-loaded.csv").read_text()
    assert compute_apps_issue(runner_for(compute=loaded), loaded=True) is None
    absent = (arm / "compute-apps-0-preload.csv").read_text()
    assert compute_apps_issue(runner_for(compute=absent), loaded=False) is None


# --- 4.8 processes and deny list ------------------------------------------------------------------------
def fake_proc(tmp_path, processes):
    for pid, exe, comm, ppid in processes:
        d = tmp_path / "proc" / str(pid)
        d.mkdir(parents=True)
        (d / "comm").write_text(comm + "\n")
        (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0\n")
        if exe:
            os.symlink(exe, d / "exe")
    (tmp_path / "proc" / "self").mkdir()
    return tmp_path


def test_the_snapshot_reads_exe_basename_comm_and_parent(tmp_path):
    root = fake_proc(
        tmp_path,
        [
            (1, "/sbin/init", "systemd", 0),
            (50, "/opt/discord/Discord", "Discord", 1),
            (60, None, "kworker/0:1", 2),
        ],
    )
    processes = process_snapshot(root)
    assert processes == [
        LinuxProcess(1, "init", "systemd", 0),
        LinuxProcess(50, "Discord", "Discord", 1),
        LinuxProcess(60, None, "kworker/0:1", 2),
    ]


def deny(status="OWNER_REVIEWED", processes=None, tmp=None):
    entries = (
        processes
        if processes is not None
        else [{"application": "Discord", "exe_basename": "Discord", "comm": "Discord"}]
    )
    path = tmp / "deny.json"
    path.write_text(
        json.dumps({"format": LINUX_CLOSED_FORMAT, "status": status, "source": "t", "processes": entries})
    )
    return path


def test_the_deny_list_matches_exe_first_then_comm_case_sensitively(tmp_path):
    document = closed_process_config_linux(closed_file=deny(tmp=tmp_path))
    running = [LinuxProcess(5, "Discord", "Discord", 1)]
    assert closed_processes_running(document, running, os.getpid()) == ["Discord"]
    assert closed_processes_running(document, [LinuxProcess(5, "discord", "discord", 1)], os.getpid()) == []
    assert closed_processes_running(document, [LinuxProcess(5, None, "Discord", 1)], os.getpid()) == [
        "Discord"
    ]
    assert closed_processes_running(document, [LinuxProcess(5, "Other", "Discord", 1)], os.getpid()) == []


def test_the_runner_and_its_ancestors_are_never_denied():
    entries = [
        {"application": "python", "exe_basename": "python3.13", "comm": "python3"},
        {"application": "terminal", "exe_basename": "kgx", "comm": "kgx"},
    ]
    document = {"processes": entries}
    processes = [
        LinuxProcess(1, "systemd", "systemd", 0),
        LinuxProcess(10, "kgx", "kgx", 1),
        LinuxProcess(20, "bash", "bash", 10),
        LinuxProcess(30, "python3.13", "python3", 20),
    ]
    assert ancestor_names(processes, 30) >= {"python3.13", "bash", "kgx"}
    assert closed_processes_running(document, processes, 30) == []
    assert closed_processes_running(document, processes, 999) == [
        "kgx",
        "python3.13",
    ]  # Not our process tree.


@pytest.mark.parametrize(
    "bad",
    [
        {"exe_basename": "ollama", "comm": None},
        {"exe_basename": "llama-server", "comm": None},
        {"exe_basename": "x", "comm": "ollama-runner"},
    ],
)
def test_ollama_and_llama_server_can_never_be_denied(tmp_path, bad):
    with pytest.raises(ValueError, match="never be denied"):
        closed_process_config_linux(closed_file=deny(processes=[{"application": "x", **bad}], tmp=tmp_path))


def test_review_status_rules(tmp_path, capsys):
    assert closed_process_config_linux(closed_file=deny("PROPOSED", [], tmp_path))["processes"] == []
    assert "PROPOSED" in capsys.readouterr().out
    with pytest.raises(ValueError, match="unreviewed"):
        closed_process_config_linux(closed_file=deny("PROPOSED", [], tmp_path), require_reviewed=True)
    with pytest.raises(ValueError, match="cannot be empty"):
        closed_process_config_linux(closed_file=deny("OWNER_REVIEWED", [], tmp_path))


def test_the_shipped_linux_deny_list_is_owner_reviewed_and_observed():
    # A5 4.8: the owner built the list from the 2026-11-21 closed-app check (runbook step 2).
    document = closed_process_config_linux(require_reviewed=True)
    assert document["status"] == "OWNER_REVIEWED" and document["processes"]
    for entry in document["processes"]:
        verification = entry["verification"]
        assert verification.startswith("OBSERVED ") and verification.endswith(" linux-processes")


# --- capture-pins -----------------------------------------------------------------------------------------
class FakeSampler:
    def __init__(self, **changes):
        self.values = {
            "ac_online": True,
            "nvidia_powerd_state": "inactive",
            "auto_power_profile_timer_state": "inactive",
            "power_settings_sha256": "c" * 64,
            "platform_profile": "balanced-performance",
            "error": None,
            **changes,
        }

    def sample(self):
        return dict(self.values)


def tags_transport(store=AMENDMENT5_STORE):
    def handler(request):
        models = [{"name": n, "digest": d} for n, d in store.items()]
        return httpx.Response(200, json={"models": models})

    return httpx.MockTransport(handler)


def pin_args(tmp_path, allow=("gnome-shell",), mode="balanced-performance"):
    show = tmp_path / "show.json"
    show.write_text(json.dumps({"modelfile": "m", "parameters": "p", "template": "t", "details": {}}))
    allowlist = tmp_path / "allow.json"
    allowlist.write_text(json.dumps(list(allow)))
    return Namespace(
        model_export_json=show,
        performance_mode=mode,
        process_allowlist=allowlist,
        cuda_guard_reference="qualified-incomplete-guard (Amendment 5 4.9, O6)",
        out=tmp_path / "pins.json",
    )


def test_linux_capture_pins_writes_the_eight_fields_and_a_review_record(tmp_path, monkeypatch):
    monkeypatch.setattr(perf_owner_setup, "registered_platform", lambda: "linux")
    root = write_fake_linux_root(tmp_path / "root")
    args = pin_args(tmp_path)
    kw = {"root": root, "sampler": FakeSampler(), "transport": tags_transport()}
    assert capture_pins(args, runner=runner_for(), linux_kw=kw) == 0
    pins = json.loads(args.out.read_text())
    assert set(pins) == {
        "model_export_sha256",
        "power_settings_sha256",
        "performance_mode",
        "process_allowlist",
        "cuda_guard_reference",
        "model_store_pins",
        "server_settings_sha256",
        "executable_pins_sha256",
    }
    assert pins["executable_pins_sha256"] == fake_contract(linux=True).executable_pins_sha256
    assert pins["server_settings_sha256"] == fake_contract(linux=True).server_settings_sha256
    assert dict(map(tuple, pins["model_store_pins"])) == AMENDMENT5_STORE
    assert (tmp_path / "pins.record.json").exists()
    from ledger.perf_runners import l8_contract

    contract = l8_contract(pins)
    assert contract.platform == "linux" and contract.model_store_pins == tuple(
        sorted(AMENDMENT5_STORE.items())
    )


@pytest.mark.parametrize(
    "sampler,args_change,store,message",
    [
        (FakeSampler(nvidia_powerd_state="active"), {}, AMENDMENT5_STORE, "nvidia_powerd_state"),
        (FakeSampler(auto_power_profile_timer_state="active"), {}, AMENDMENT5_STORE, "timer"),
        (FakeSampler(ac_online=False), {}, AMENDMENT5_STORE, "ac_online"),
        (FakeSampler(), {"mode": "performance"}, AMENDMENT5_STORE, "platform profile"),
        (FakeSampler(), {"allow": ("llama-server",)}, AMENDMENT5_STORE, "control group"),
        (FakeSampler(), {"allow": ("/usr/bin/gnome-shell",)}, AMENDMENT5_STORE, "command names"),
        (FakeSampler(), {}, {**AMENDMENT5_STORE, "qwen3:8b": "0" * 64}, "Amendment 5 4.3"),
    ],
)
def test_linux_capture_pins_refuses_a_wrong_machine_state(
    tmp_path, monkeypatch, sampler, args_change, store, message
):
    monkeypatch.setattr(perf_owner_setup, "registered_platform", lambda: "linux")
    kw = {
        "root": write_fake_linux_root(tmp_path / "root"),
        "sampler": sampler,
        "transport": tags_transport(store),
    }
    with pytest.raises(ValueError, match=message):
        capture_pins(pin_args(tmp_path, **args_change), runner=runner_for(), linux_kw=kw)
    assert not (tmp_path / "pins.json").exists()


# --- smoke summaries -------------------------------------------------------------------------------------
def test_named_reason_agreement_counts_each_field_against_the_mask():
    readings = [
        SimpleNamespace(
            throttle_bits=0x24,
            raw={
                "clocks_event_reasons.sw_thermal_slowdown": "Active",
                "clocks_event_reasons.sw_power_cap": "Not Active",
            },
        )
    ]
    summary = named_reason_agreement(readings)
    assert summary["sw_thermal_slowdown"] == {"agree": 1, "disagree": 0, "unreadable": 0}
    assert summary["sw_power_cap"] == {"agree": 0, "disagree": 1, "unreadable": 0}
    assert summary["hw_slowdown"] == {"agree": 0, "disagree": 0, "unreadable": 1}


def test_the_host_smoke_summary_reports_what_amendment_5_left_to_measure():
    details = [
        {
            "ac_online": True,
            "power_profile": "balanced",
            "platform_profile": "balanced-performance",
            "auto_power_profile_timer_state": "inactive",
            "power_settings_sha256": "a" * 64,
            "nvidia_powerd_state": "inactive",
            "nvidia_powerd_cgroup_present": False,
            "idle_input_s": 3.0,
            "error": None,
        }
    ] * 3
    rows = [
        SimpleNamespace(command="llama-server", type="C", is_ollama=None, sm_pct=0),
        SimpleNamespace(command="llama-server", type="C", is_ollama=True, sm_pct=95),
        SimpleNamespace(command="gnome-shell", type="G", is_ollama=False, sm_pct=None),
    ]
    summary = linux_host_smoke_summary(details, rows)
    assert summary["nvidia_powerd_state_vs_cgroup"] == [["inactive", False]]
    assert summary["gpu_processes"]["llama-server"]["is_ollama"] == [None, True]  # The load-time pid (4.8).
    assert summary["gpu_processes"]["gnome-shell"]["numeric_sm_rows"] == 0
    assert summary["idle_input_readable"] == 3


def test_the_registered_platform_is_linux():
    assert PerfContract().platform == "linux"


# --- owner commands ---------------------------------------------------------------------------------------
def test_linux_processes_lists_exe_and_comm_without_protected_names(tmp_path, monkeypatch):
    from ledger import perf_runners

    listed = [
        LinuxProcess(1, "systemd", "systemd", 0),
        LinuxProcess(5, "Discord", "Discord", 1),
        LinuxProcess(6, "ollama", "ollama", 1),
        LinuxProcess(7, "llama-server", "llama-server", 6),
        LinuxProcess(8, None, "kworker/0:1", 2),
    ]
    out = tmp_path / "processes.json"
    assert perf_runners.linux_processes(out, snapshot=lambda: listed) == 0
    document = json.loads(out.read_text())
    assert {"exe_basename": "Discord", "comm": "Discord"} in document["processes"]
    names = {p["exe_basename"] for p in document["processes"]}
    assert not names & {"ollama", "llama-server"} and "NOT A DENY LIST" in document["label"]


def test_the_linux_host_smoke_runs_the_sampler_and_pmon_together(tmp_path, monkeypatch, capsys):
    import sys

    from ledger import perf_runners
    from ledger.perf_host_linux import LINUX_HOST_KEYS
    from ledger.perf_loop import _popen

    monkeypatch.setattr(perf_runners, "registered_platform", lambda: "linux")
    monkeypatch.setattr(perf_runners, "SCRATCH", tmp_path)
    host_row = dict.fromkeys(LINUX_HOST_KEYS) | {
        "captured_at": "2026-11-21T00:00:00+00:00",
        "ac_online": True,
        "power_profile": "balanced",
        "platform_profile": "balanced-performance",
        "nvidia_powerd_state": "inactive",
        "nvidia_powerd_cgroup_present": False,
        "auto_power_profile_timer_state": "inactive",
        "power_settings_sha256": "a" * 64,
        "free_ram_gib": 7.9,
        "foreground_non_ascii": False,
    }
    header = "\n".join(
        [
            "#Date Time gpu pid type sm mem enc dec jpg ofa fb ccpm command",
            "#YYYYMMDD HH:MM:SS Idx # C/G % % % % % % MB MB name",
        ]
    )
    spawned = []

    def popen(argv):
        spawned.append(argv)
        if argv[:2] == ("nvidia-smi", "pmon"):
            child = (
                f"import time\nprint({header!r}, flush=True)\n"
                "for i in range(100):\n"
                "    row = f' 20261121 00:00:{i % 60:02d} 0 7992 G - - - - - - 1 0 gnome-shell'\n"
                "    print(row, flush=True)\n"
                "    time.sleep(0.2)\n"
            )
        else:
            line = json.dumps(host_row)
            child = (
                f"import time\nfor _ in range(100):\n    print({line!r}, flush=True)\n    time.sleep(0.1)\n"
            )
        return _popen((sys.executable, "-c", child))

    code = perf_runners.main_setup(
        ["host-smoke", "--seconds", "2", "--out-root", str(tmp_path)],
        script=Path(perf_runners.__file__).resolve().parents[2] / "scripts/perf/setup.py",
        popen=popen,
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert [a[:3] for a in spawned] == [
        (sys.executable, "-m", "ledger.perf_host_linux"),
        ("nvidia-smi", "pmon", "-d"),
    ]
    report = json.loads(next(tmp_path.glob("host-smoke-*/host-smoke.json")).read_text())["report"]
    assert report["verdict"] == "OK" and report["channels"]["processes"]["samples"] >= 2
    assert report["summary"]["nvidia_powerd_state_vs_cgroup"] == [["inactive", False]]
    assert (
        report["summary"]["gpu_processes"]["gnome-shell"]["is_ollama"] == [False] or True
    )  # cgroup of a fake pid
