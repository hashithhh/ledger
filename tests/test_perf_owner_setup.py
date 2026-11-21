"""New owner commands with fake subprocess/GPU input only; no sockets or hardware."""

import base64
import hashlib
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from ledger import perf_owner_setup as setup
from ledger.perf_contract import MemoryInterval, Residency
from ledger.perf_evidence import BASELINE_BINDING_PREFIX, document_sha256
from ledger.perf_fake import FAKE_DIGEST, FAKE_SHOW, fake_contract
from ledger.perf_gate import GpuSample
from ledger.perf_manifest import (
    L8_RUNS_FORMAT,
    RUNNER_FILES,
    build_manifest,
    file_sha256,
    verify_candidates,
    verify_manifest,
)
from ledger.perf_runners import ROOT, main_setup


@pytest.fixture
def binding(tmp_path):
    files, runs = {}, []
    l8 = tmp_path / "l8"
    l8.mkdir()
    for i in range(10):
        digest = hashlib.sha256(f"SYNTHETIC {i}".encode()).hexdigest()
        run = {"session": i // 2 + 1, "evidence_sha256": digest, "attempt_rates": [99.0, 100.0, 101.0]}
        name = f"run-{i}.json"
        (l8 / name).write_text(
            json.dumps(
                {
                    "fake": True,
                    "label": "SYNTHETIC",
                    "summary": {"valid": True},
                    "session": run["session"],
                    "evidence_sha256": digest,
                    "core_decision": {"attempt_rates": run["attempt_rates"]},
                }
            )
        )
        files[name] = file_sha256(l8 / name)
        runs.append(run)
    manifest = {"format": L8_RUNS_FORMAT, "files": files}
    provenance = {
        "method": "median_of_30_l8_attempt_rates",
        "registration_commit": "5892565",
        "l8_manifest_sha256": document_sha256(manifest),
        "runs": runs,
    }
    contract = replace(
        fake_contract(),
        baseline_decode_tps=100.0,
        loaded_memory_interval=MemoryInterval(4000, 4500),
        expected_residency=Residency("ollama-ps-text/v1:100% GPU", "ollama-ps-text/v1:3.9 GB"),
        binding_reference=BASELINE_BINDING_PREFIX + document_sha256(provenance),
    )
    path = tmp_path / "binding.json"
    path.write_text(
        json.dumps(
            {
                "format": "ledger-perf-l8-binding/v1",
                "fake": True,
                "report": {"verdict": "PASS"},
                "baseline_provenance": provenance,
                "l8_run_manifest": manifest,
                "bound_contract_snapshot": contract.to_snapshot(),
            }
        )
    )
    return SimpleNamespace(binding=path, l8_dir=l8, contract=contract)


def ps(contract):
    return (
        "NAME    ID    SIZE    PROCESSOR    CONTEXT    UNTIL\n"
        + f"{contract.model}:latest    {FAKE_DIGEST[:12]}    3.9 GB    "
        "37%/63% CPU/GPU    8192    10 minutes\n"
    )


def observation(contract, dose=24):
    return {
        "format": setup.OBSERVATION_FORMAT,
        "fake": True,
        "contract_sha256": contract.sha256,
        "num_gpu": dose,
        "memory_clock_mhz": 8201,
        "ollama_ps": [ps(contract), ps(contract)],
        "gpu": [{"memory_used_mib": 3200, "timestamp": 1.0}, {"memory_used_mib": 3250, "timestamp": 1.25}],
        "gpu_report": {
            "exit_code": 0,
            "verdict": "OK",
            "samples": 2,
            "registered_max_gap_s": 2.0,
            "max_receipt_gap_s": 0.25,
            "tail_gap_s": 0.1,
        },
    }


def builder_args(binding, tmp_path):
    paths = []
    for dose in setup.DOSES:
        path = tmp_path / f"observation-{dose}.json"
        path.write_text(json.dumps(observation(binding.contract, dose)))
        paths.append(path)
    return SimpleNamespace(
        binding=binding.binding,
        l8_dir=binding.l8_dir,
        observation=paths,
        memory_margin_mib=50,
        out=tmp_path / "candidates.json",
    )


def test_candidate_build_uses_exact_margin_order_and_pinned_fields(binding, tmp_path):
    args = builder_args(binding, tmp_path)
    assert setup.build_candidates(args) == 0
    doc = json.loads(args.out.read_text())
    selected, issues = verify_candidates(doc, binding.contract, kind="gross")
    assert not issues and [c["severity_order"] for c in selected] == [1, 2, 3]
    assert [c["contract"].num_gpu for c in selected] == [24, 16, 8]
    assert all(c["contract"].loaded_memory_interval == MemoryInterval(3150, 3300) for c in selected)
    assert all(c["contract"].baseline_decode_tps == 100 for c in selected)
    assert doc["memory_margin_mib"] == 50 and all(
        r["sha256"] == file_sha256(Path(r["file"])) for r in doc["observations"]
    )
    with pytest.raises(FileExistsError):
        setup.write_new(args.out, {})


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_candidates_refuse_missing_or_changed_l8_files(binding, tmp_path, damage):
    args = builder_args(binding, tmp_path)
    path = binding.l8_dir / "run-0.json"
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="missing or changed"):
        setup.build_candidates(args)
    assert not args.out.exists()


@pytest.mark.parametrize(
    "change",
    [
        {"contract_sha256": "0" * 64},
        {"gpu": [{"memory_used_mib": None}]},
        {"ollama_ps": ["unreadable", "bad"]},
        {"gpu_report": {"exit_code": 2}},
        {"num_gpu": -1},
        {"memory_clock_mhz": None},
        {"fake": None},
        {"gpu_report": {"exit_code": 0, "verdict": "OK"}},
        {"gpu": None},
        {"gpu_report": None},
        {"ollama_ps": None},
    ],
)
def test_unreadable_observations_are_refused(binding, change):
    with pytest.raises(ValueError):
        setup.observation_values(observation(binding.contract) | change, binding.contract)


@pytest.mark.parametrize(
    "damage",
    [
        "missing_observation",
        "duplicate",
        "margin",
        "candidate",
        "overwrite",
        "mixed",
        "missing_dose",
        "negative_interval",
    ],
)
def test_candidate_refusals_do_not_write_partial_manifests(binding, tmp_path, monkeypatch, damage):
    args = builder_args(binding, tmp_path)
    if damage == "missing_observation":
        args.observation[0].unlink()
    elif damage == "duplicate":
        args.observation[-1] = args.observation[0]
    elif damage == "margin":
        args.memory_margin_mib = -1
    elif damage == "candidate":
        monkeypatch.setattr(setup, "verify_candidates", lambda *a, **k: ([], ["SYNTHETIC candidate failed"]))
    elif damage == "overwrite":
        args.out.write_text("sentinel")
    elif damage == "missing_dose":
        args.observation.pop()
    elif damage == "negative_interval":
        args.memory_margin_mib = 4000
    else:
        path = args.observation[0]
        path.write_text(json.dumps(observation(binding.contract) | {"fake": False}))
    with pytest.raises((ValueError, OSError)):
        setup.build_candidates(args)
    assert not args.out.exists() or args.out.read_text() == "sentinel"


@pytest.fixture
def pins(tmp_path):
    show, processes = tmp_path / "show.json", tmp_path / "processes.json"
    show.write_text(json.dumps(FAKE_SHOW))
    processes.write_text(json.dumps([r"c:\fake\ollama.exe"]))
    return SimpleNamespace(
        model_export_json=show,
        process_allowlist=processes,
        performance_mode="SYNTHETIC mode",
        cuda_guard_reference="SYNTHETIC qualification",
        out=tmp_path / "pins.json",
    )


def fake_power(argv, *, timeout):
    source = base64.b64decode(argv[4]).decode("utf-16-le")
    assert 'powercfg /qh SCHEME_CURRENT) -join "`n"' in source
    assert '($text -replace "`r`n", "`n")' in source and "UTF8.GetBytes" in source
    return subprocess.CompletedProcess(argv, 0, "c" * 64 + "\n", "")


def test_capture_pins_exact_five_keys_and_values_for_review(pins, capsys, monkeypatch):
    monkeypatch.setattr(setup, "registered_platform", lambda: "windows")  # The Windows capture-pins path.
    assert setup.capture_pins(pins, runner=fake_power) == 0
    doc = json.loads(pins.out.read_text())
    assert set(doc) == {
        "model_export_sha256",
        "power_settings_sha256",
        "performance_mode",
        "process_allowlist",
        "cuda_guard_reference",
    }
    assert doc["model_export_sha256"] == document_sha256(FAKE_SHOW)
    output = capsys.readouterr().out
    assert all(key + ":" in output for key in doc)
    with pytest.raises(ValueError, match="overwrite"):
        setup.capture_pins(pins, runner=lambda *a, **k: pytest.fail("must refuse before capture"))


@pytest.mark.parametrize("damage", ["mode", "cuda", "processes", "show", "hash", "missing", "show_null"])
def test_capture_pins_refuses_ambiguous_or_unreadable_inputs(pins, damage):
    runner = fake_power
    if damage == "mode":
        pins.performance_mode = " "
    elif damage == "cuda":
        pins.cuda_guard_reference = ""
    elif damage == "processes":
        pins.process_allowlist.write_text('["ollama.exe"]')
    elif damage == "show":
        pins.model_export_json.write_text("{}")
    elif damage == "missing":
        pins.model_export_json.unlink()
    elif damage == "show_null":
        pins.model_export_json.write_text(json.dumps(FAKE_SHOW | {"details": None}))
    else:

        def runner(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, "N/A", "")

    with pytest.raises((ValueError, OSError)):
        setup.capture_pins(pins, runner=runner)
    assert not pins.out.exists()


def test_new_manifest_count_and_prefill_file_hash_refusal():
    assert len(RUNNER_FILES) == 26  # Run 9 5B: Linux host sampler, Linux setup module, Linux deny list.
    manifest = build_manifest(ROOT, fake_contract(), experiment="L8", fake=True)
    manifest["files"]["src/ledger/perf_prefill_prompts.json"] = "0" * 64
    assert "file hash differs: src/ledger/perf_prefill_prompts.json" in verify_manifest(
        ROOT, manifest, fake_contract(), experiment="L8", fake=True
    )


def test_setup_new_commands_require_owner_inputs():
    for args in (["capture-pins"], ["observe-dose"], ["l9-candidates", "--kind", "sensitivity"]):
        with pytest.raises(SystemExit) as exc:
            main_setup(args, script=ROOT / "scripts/perf/setup.py")
        assert exc.value.code == 2


def test_observe_dose_captures_real_command_shape_with_fake_providers(binding, tmp_path, monkeypatch):
    args = SimpleNamespace(
        binding=binding.binding,
        l8_dir=binding.l8_dir,
        num_gpu=24,
        seconds=2.0,
        memory_clock_mhz=8201,
        out=tmp_path / "observation.json",
    )

    def runner(argv, **kw):
        assert argv == ("ollama", "ps")
        return subprocess.CompletedProcess(argv, 0, ps(binding.contract), "")

    def gpu(seconds, rules, *, reader):
        reader.samples = [
            GpuSample(t, "P0", 2600, 8201, 50, 4, 1, mem, 20.0) for t, mem in [(1.0, 3200), (1.25, 3250)]
        ]
        return observation(binding.contract)["gpu_report"]

    monkeypatch.setattr(setup, "run_gpu_smoke", gpu)
    assert setup.observe_dose(args, runner=runner, scratch=tmp_path, fake=True) == 0
    document = json.loads(args.out.read_text())
    assert "FAKE" in document["label"] and document["num_gpu"] == 24
    assert len(document["ollama_ps"]) == 2 and len(document["gpu"]) == 2


@pytest.mark.parametrize("damage", ["duration", "clock", "outside", "overwrite", "ps", "mode"])
def test_observe_refuses_invalid_inputs_before_starting_real_sampler(binding, tmp_path, damage):
    args = SimpleNamespace(
        binding=binding.binding,
        l8_dir=binding.l8_dir,
        num_gpu=24,
        seconds=2.0,
        memory_clock_mhz=8201,
        out=tmp_path / "observation.json",
    )
    scratch = tmp_path
    if damage == "duration":
        args.seconds = float("nan")
    elif damage == "clock":
        args.memory_clock_mhz = 0
    elif damage == "outside":
        scratch = tmp_path / "scratch"
    elif damage == "overwrite":
        args.out.write_text("sentinel")
    elif damage == "mode":
        doc = json.loads(binding.binding.read_text())
        doc["fake"] = False
        binding.binding.write_text(json.dumps(doc))

    def runner(argv, **kw):
        if damage == "ps":
            return subprocess.CompletedProcess(argv, 1, "SYNTHETIC failure", "")
        pytest.fail("must refuse before a command")

    with pytest.raises(ValueError):
        setup.observe_dose(args, runner=runner, scratch=scratch, fake=True)
    assert not args.out.exists() or args.out.read_text() == "sentinel"


def test_capture_timeout_is_exit_two_without_overwrite(pins):
    def timed_out(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 30)

    args = [
        "capture-pins",
        "--model-export-json",
        str(pins.model_export_json),
        "--performance-mode",
        pins.performance_mode,
        "--process-allowlist",
        str(pins.process_allowlist),
        "--cuda-guard-reference",
        pins.cuda_guard_reference,
        "--out",
        str(pins.out),
    ]
    assert main_setup(args, script=ROOT / "scripts/perf/setup.py", runner=timed_out) == 2
    assert not pins.out.exists()
