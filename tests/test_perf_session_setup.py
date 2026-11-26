"""Session setup refusal boundaries; only fake HTTP, process snapshots, disks and host rows."""

import json
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from test_perf_host_smoke import ROW

from ledger import perf_linux_setup, perf_preflight, perf_rehearsal, perf_runners
from ledger.perf_contract import PerfContract
from ledger.perf_fake import fake_contract
from ledger.perf_linux_setup import LINUX_CLOSED_FORMAT
from ledger.perf_loop import HOST_LOOP_SCRIPT, LoopReader, parse_host_line

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def setup_providers(tmp_path, monkeypatch):
    original = json.loads(perf_preflight.CLOSED_PROCESSES.read_text(encoding="utf-8"))
    closed = tmp_path / "closed.json"

    linux = tmp_path / "closed-linux.json"
    linux_entry = {"application": "FAKE", "exe_basename": "fake-closed-app", "comm": "fake-closed-app"}

    def status(value):
        closed.write_text(json.dumps(original | {"status": value}), encoding="utf-8", newline="\n")
        document = {
            "format": LINUX_CLOSED_FORMAT,
            "status": value,
            "source": "FAKE",
            "processes": [linux_entry],
        }
        linux.write_text(json.dumps(document), encoding="utf-8", newline="\n")

    status("OWNER_REVIEWED")
    monkeypatch.setattr(perf_preflight, "CLOSED_PROCESSES", closed)
    # Linux contracts (Amendment 5 4.8): the Linux deny file and a /proc snapshot without it running.
    monkeypatch.setattr(perf_linux_setup, "CLOSED_PROCESSES_LINUX", linux)
    monkeypatch.setattr(perf_preflight, "process_snapshot", lambda: [])
    monkeypatch.setattr(perf_runners, "SCRATCH", tmp_path / "scratchpad")
    monkeypatch.setattr(perf_preflight.shutil, "disk_usage", lambda path: SimpleNamespace(free=10**12))

    def processes(argv, *, timeout):
        assert argv[0] == "powershell.exe" and timeout == 3  # Windows-shape contracts only.
        return subprocess.CompletedProcess(argv, 0, "[]", "")

    monkeypatch.setattr(perf_runners, "run_command", processes)
    monkeypatch.setattr("ledger.perf_telemetry.run_command", processes)
    # Amendment 5 10.5: a real Linux rehearsal runs on the owner's pinned contract (capture-pins first).
    pinned = replace(PerfContract(), power_settings_sha256="e" * 64, process_allowlist=("gnome-shell",))
    contract = tmp_path / "l8-contract.json"
    contract.write_text(json.dumps(pinned.to_snapshot()), encoding="utf-8", newline="\n")
    return SimpleNamespace(root=tmp_path / "scratchpad" / "outputs", status=status, contract=contract)


def fake_version(contract, result=200):
    def handler(request):
        assert request.url == "http://127.0.0.1:11434/api/version"
        if result is None:
            raise httpx.ConnectError("FAKE stopped server", request=request)
        if result == "bad-json":
            return httpx.Response(200, content=b"broken")
        if result == "wrong-version":
            return httpx.Response(200, json={"version": "wrong"})
        if result == "missing-version":
            return httpx.Response(200, json={})
        return httpx.Response(result, json={"version": contract.ollama_version})

    return perf_preflight.session_ollama_check(contract, transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("result", [None, 503, "bad-json", "wrong-version", "missing-version"])
def test_session_version_refuses_unavailable_unreadable_or_changed_version(result):
    with pytest.raises(ValueError, match="ollama_session_unavailable"):
        fake_version(PerfContract(), result)


def test_session_version_uses_metadata_only_with_existing_deadline():
    def handler(request):
        assert request.method == "GET" and request.url.path == "/api/version"
        assert request.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 3.0)
        return httpx.Response(200, json={"version": PerfContract().ollama_version})

    got = perf_preflight.session_ollama_check(PerfContract(), transport=httpx.MockTransport(handler))
    assert got == {"endpoint": "/api/version", "version": "0.40.16"}  # Amendment 5 4.2.


def entrypoint(kind, root, monkeypatch):
    contract = fake_contract()
    ctx = SimpleNamespace(
        fake=False,
        contract=contract,
        experiment="L9-gross" if kind.startswith("L9") else kind,
        candidates=[{"name": "dose", "severity_order": 1, "contract": contract}],
    )

    def context(args, **kwargs):
        ctx.args = args
        return ctx

    monkeypatch.setattr(perf_runners, "Context", context)
    common = ["--manifest", "unused.json", "--out-root", str(root)]
    if kind == "L8":
        return perf_runners.main_l8, ["run", "--session", "1", "--contract", "unused.json", *common]
    common += ["--binding", "unused.json", "--l8-dir", "unused"]
    if kind == "L10":
        return perf_runners.main_l10, ["run", "--session", "1", *common]
    common += ["--candidates", "unused.json"]
    return perf_runners.main_l9_gross, (
        ["calibrate", "--dose", "dose", "--pair", "1", *common]
        if kind == "L9-calibrate"
        else ["detect", "--round", "1", *common]
    )


@pytest.mark.parametrize("kind", ["L8", "L10", "L9-calibrate", "L9-detect"])
@pytest.mark.parametrize("refusal", ["ollama", "status"])
def test_session_refusals_leave_no_folder_checklist_or_run_documents(
    setup_providers, monkeypatch, capsys, kind, refusal
):
    state = setup_providers
    if refusal == "status":
        state.status("PROPOSED")
        monkeypatch.setattr(
            perf_runners, "session_ollama_check", lambda contract: pytest.fail("status first")
        )
    else:
        monkeypatch.setattr(perf_runners, "session_ollama_check", lambda c: fake_version(c, None))
    main, args = entrypoint(kind, state.root, monkeypatch)
    assert (
        main(args, script=ROOT / "scripts/perf/setup.py", ask=lambda prompt: pytest.fail("no checklist")) == 2
    )
    lines = capsys.readouterr().out.splitlines()
    refused = [line for line in lines if line.startswith("REFUSED")]
    assert len(refused) == 1
    assert ("ollama_session_unavailable" if refusal == "ollama" else "OWNER_REVIEWED") in refused[0]
    assert not state.root.exists()  # No directory, session.json, run, slot, pair or round file.


@pytest.mark.parametrize("refusal", ["disk", "process", "checklist"])
def test_other_session_preflight_refusals_also_leave_no_folder(setup_providers, monkeypatch, refusal):
    state = setup_providers
    monkeypatch.setattr(perf_runners, "session_ollama_check", fake_version)
    if refusal == "disk":
        monkeypatch.setattr(perf_preflight.shutil, "disk_usage", lambda path: SimpleNamespace(free=0))
    elif refusal == "process":
        monkeypatch.setattr(
            perf_runners, "run_command", lambda *a, **kw: subprocess.CompletedProcess(a, 0, '["Claude"]', "")
        )
    main, args = entrypoint("L10", state.root, monkeypatch)
    assert main(args, script=ROOT / "scripts/perf/setup.py", ask=lambda prompt: "no") == 2
    assert not state.root.exists()


def test_reviewed_real_session_checks_ollama_before_checklist_without_writing(setup_providers, monkeypatch):
    events = []

    def version(contract):
        events.append("version")
        return fake_version(contract)

    monkeypatch.setattr(perf_runners, "session_ollama_check", version)
    answers = iter(["yes"] * 4 + ["declared mode", "no"])

    def ask(prompt):
        assert events and events[0] == "version"
        events.append("checklist")
        return next(answers)

    ctx = SimpleNamespace(
        fake=False,
        contract=fake_contract(),
        experiment="L10",
        args=SimpleNamespace(cmd="run", out_root=setup_providers.root),
    )
    session = perf_runners.Session(ctx, 1, ask=ask)
    assert session.build_preflight["closed_file_status"] == "OWNER_REVIEWED"
    assert session.build_preflight["ollama_session"]["version"] == ctx.contract.ollama_version
    assert not setup_providers.root.exists()


@pytest.mark.parametrize("status", ["PROPOSED", "OWNER_REVIEWED"])
def test_dry_session_records_deny_status_without_real_providers(setup_providers, tmp_path, capsys, status):
    setup_providers.status(status)
    ctx = SimpleNamespace(
        fake=True, contract=fake_contract(), experiment="L10", args=SimpleNamespace(dry_run_scenario="pass")
    )
    session = perf_runners.Session(ctx, 1)
    session.close(tmp_path)
    document = json.loads((tmp_path / "session.json").read_text())
    assert document["build_preflight"]["closed_file_status"] == status
    text = capsys.readouterr().out
    assert f"deny-list status: {status}" in text
    assert ("WARNING: deny-list status PROPOSED" in text) is (status == "PROPOSED")


@pytest.mark.parametrize("dry", [False, True])
def test_rehearsal_unavailable_ollama_refuses_before_output_or_checklist(
    setup_providers, monkeypatch, capsys, dry
):
    setup_providers.status("PROPOSED")
    monkeypatch.setattr(perf_rehearsal, "session_ollama_check", lambda c, **kw: fake_version(c, None))
    monkeypatch.setattr(perf_rehearsal, "confirm_checklist", lambda *a, **kw: pytest.fail("no checklist"))
    args = ["rehearse", "--out-root", str(setup_providers.root)]
    args += ["--dry-run"] if dry else ["--contract", str(setup_providers.contract)]
    assert perf_runners.main_setup(args, script=ROOT / "scripts/perf/setup.py") == 2
    assert not setup_providers.root.exists()
    assert "REFUSED (exit 2): ollama_session_unavailable" in capsys.readouterr().out


@pytest.mark.parametrize("status", ["PROPOSED", "OWNER_REVIEWED"])
def test_hardware_rehearsal_accepts_and_records_status_using_only_fake_providers(
    setup_providers, monkeypatch, capsys, status
):
    setup_providers.status(status)
    monkeypatch.setattr(perf_rehearsal, "session_ollama_check", fake_version)
    monkeypatch.setattr(
        perf_rehearsal,
        "confirm_checklist",
        lambda *a, **kw: perf_preflight.fake_checklist(PerfContract(), rebooted=None),
    )

    def no_hardware(*args, **kwargs):
        raise ValueError("FAKE stop after successful setup")

    monkeypatch.setattr(perf_runners, "production_environment", no_hardware)
    assert (
        perf_runners.main_setup(
            [
                *("rehearse", "--out-root", str(setup_providers.root)),
                *("--contract", str(setup_providers.contract)),
            ],
            script=ROOT / "scripts/perf/setup.py",
        )
        == 2
    )
    report = json.loads(next(setup_providers.root.glob("rehearsal-*/rehearsal.json")).read_text())
    pinned = report["contract_snapshot"]["contract"]
    assert pinned["power_settings_sha256"] == "e" * 64 and pinned["process_allowlist"] == ["gnome-shell"]
    assert report["closed_file_status"] == status
    assert report["build_preflight"]["closed_file_status"] == status
    assert report["failure"] == "ValueError: FAKE stop after successful setup"
    assert f"deny-list status: {status}" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ([], "a real Linux rehearsal needs --contract"),
        (["--dry-run", "--contract", "CONTRACT"], "--contract applies to real rehearsals only"),
        (["--contract", "FAKE"], "needs a real Linux contract, not a FAKE or Windows one"),
        (["--contract", "MISSING"], "rehearsal contract refused"),
    ],
)
def test_real_linux_rehearsal_needs_the_pinned_contract_before_output_or_checklist(
    setup_providers, monkeypatch, capsys, tmp_path, extra, message
):
    # Amendment 5 10.5: the registered defaults carry no power-settings hash (4.5 rule 5) or allowlist
    # (4.8), so without the owner's pinned contract every real Linux preflight failed power_settings_changed.
    fake = tmp_path / "fake-contract.json"
    fake.write_text(json.dumps(fake_contract(linux=True).to_snapshot()), encoding="utf-8", newline="\n")
    swap = {"CONTRACT": str(setup_providers.contract), "FAKE": str(fake), "MISSING": str(tmp_path / "none")}
    monkeypatch.setattr(perf_rehearsal, "session_ollama_check", lambda c, **kw: pytest.fail("no Ollama"))
    monkeypatch.setattr(perf_rehearsal, "confirm_checklist", lambda *a, **kw: pytest.fail("no checklist"))
    args = ["rehearse", "--out-root", str(setup_providers.root), *(swap.get(a, a) for a in extra)]
    assert perf_runners.main_setup(args, script=ROOT / "scripts/perf/setup.py") == 2
    assert not setup_providers.root.exists()
    assert message in capsys.readouterr().out


def test_windows_rehearsal_keeps_the_registered_defaults_and_refuses_a_contract(setup_providers, monkeypatch):
    monkeypatch.setattr(perf_rehearsal, "registered_platform", lambda: "windows")
    monkeypatch.setattr(perf_rehearsal, "session_ollama_check", lambda c, **kw: pytest.fail("no Ollama"))
    args = ["rehearse", "--out-root", str(setup_providers.root), "--contract", str(setup_providers.contract)]
    assert perf_runners.main_setup(args, script=ROOT / "scripts/perf/setup.py") == 2
    assert not setup_providers.root.exists()


@pytest.mark.parametrize("name", ["日本語", "café", "name\ncontrol"])
def test_foreground_non_ascii_is_null_flagged_and_keeps_host_readable(name):
    reader = LoopReader("host", (), parse_host_line, max_gap_s=3, startup_s=15, clock=lambda: 1)
    reader.start(spawn=False)
    reader.feed(json.dumps(ROW | {"foreground_process": name}), 1)
    assert reader.check() is None and reader.samples[0].counters_readable
    assert reader.details[0]["foreground_process"] is None
    assert reader.details[0]["foreground_non_ascii"] is True
    assert reader.samples[0] == parse_host_line(json.dumps(ROW), 1)[0]


def test_sampler_source_contains_encoding_failure_and_ascii_filter_before_emission():
    assert (
        "try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }"
        in HOST_LOOP_SCRIPT
    )
    assert "$foregroundName -cmatch '^[\\x20-\\x7E]+$'" in HOST_LOOP_SCRIPT
    assert "else { $row.foreground_non_ascii = $true }" in HOST_LOOP_SCRIPT
    assert "foreground_process = $null; foreground_non_ascii = $false" in HOST_LOOP_SCRIPT
    sample, detail = parse_host_line(
        json.dumps(
            ROW
            | {
                "foreground_process": None,
                "foreground_non_ascii": True,
            }
        ),
        1,
    )
    assert sample.counters_readable and detail["foreground_non_ascii"]
