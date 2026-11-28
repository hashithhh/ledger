"""Gate 4 runners end to end in DRY-RUN mode: fake server, virtual time, no GPU/Ollama. CORRECTNESS ONLY."""

import hashlib
import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from conftest import make_client, make_project
from perf_support import perf_payload

from ledger.perf_contract import PerfContract
from ledger.perf_fake import FAKE_LABEL, fake_contract
from ledger.perf_gate import baseline_rate
from ledger.perf_protocol import gate_result
from ledger.perf_runners import main_l8, main_l9_gross, main_l9_sensitivity, main_l10, main_setup

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts" / "perf"


def setup(*argv):
    return main_setup(list(argv), script=SCRIPTS / "setup.py")


@pytest.fixture(scope="module")
def dry(tmp_path_factory):
    """Five fake L8 sessions -> PASS -> FAKE binding, with B derived from the run files."""
    d = tmp_path_factory.mktemp("perf-dry")
    contract, manifest, runs, binding = (
        d / "contract.json",
        d / "l8.json",
        d / "l8-runs",
        d / "l8-binding.json",
    )
    assert setup("l8-contract", "--dry-run", "--out", str(contract)) == 0
    assert (
        setup(
            "manifest", "--experiment", "L8", "--contract", str(contract), "--dry-run", "--out", str(manifest)
        )
        == 0
    )
    common = ["--contract", str(contract), "--manifest", str(manifest), "--out-root", str(runs), "--dry-run"]
    for session in range(1, 6):
        assert main_l8(["run", "--session", str(session), *common], script=SCRIPTS / "l8.py") == 0
    assert (
        main_l8(
            ["aggregate", "--l8-dir", str(runs), "--out", str(binding), *common], script=SCRIPTS / "l8.py"
        )
        == 0
    )
    manifests = {}
    for experiment in ("L10", "L9-gross", "L9-sensitivity"):
        path = d / f"{experiment}.json"
        args = [
            "manifest",
            "--experiment",
            experiment,
            "--binding",
            str(binding),
            "--dry-run",
            "--out",
            str(path),
        ]
        if experiment.startswith("L9"):
            kind = experiment.split("-")[1]
            candidates = d / f"candidates-{kind}.json"
            assert (
                setup("fake-candidates", "--binding", str(binding), "--kind", kind, "--out", str(candidates))
                == 0
            )
            args += ["--candidates", str(candidates)]
        assert setup(*args) == 0
        manifests[experiment] = path
    return SimpleNamespace(
        dir=d,
        contract=contract,
        l8_manifest=manifest,
        runs=runs,
        binding=binding,
        l10_manifest=manifests["L10"],
        gross_manifest=manifests["L9-gross"],
        sensitivity_manifest=manifests["L9-sensitivity"],
    )


def bound_args(dry, manifest, out, scenario="pass", l8_dir=None):
    return [
        "--binding",
        str(dry.binding),
        "--l8-dir",
        str(l8_dir or dry.runs),
        "--manifest",
        str(manifest),
        "--out-root",
        str(out),
        "--dry-run",
        "--dry-run-scenario",
        scenario,
    ]


def test_l8_dry_run_binds_b_only_from_the_l8_run_files(dry):
    binding = json.loads(dry.binding.read_text())
    assert (
        binding["report"]["verdict"] == "PASS" and binding["fake"] is True and binding["label"] == FAKE_LABEL
    )
    run_files = sorted(dry.runs.glob("L8-session*/run-*.json"))
    assert len(run_files) == 10
    rates = []
    for path in run_files:
        document = json.loads(path.read_text())
        assert document["label"] == FAKE_LABEL and document["fake"] is True and "record" not in document
        assert document["summary"]["valid"] and document["decision"]["reasons"] == ["contract_unbound"]
        rates += document["core_decision"]["attempt_rates"]
    contract = PerfContract.from_snapshot(binding["bound_contract_snapshot"])
    assert contract.baseline_decode_tps == baseline_rate(rates)
    assert contract.binding_reference.startswith("baseline-provenance:sha256:")


@pytest.mark.parametrize(
    "scenario,needle",
    [
        ("low_ram", "[ram_below_floor]"),
        ("preload_vram", "[preload_vram_invalid]"),
        ("wrong_scheme", "[power_settings_changed]"),  # Linux dry run: the 4.5 rule 5 hash, not a GUID.
        ("no_unload", "[model_not_unloaded]"),
        ("gpu_stall", "gpu_stalled"),
        ("timeout", "request_timeout"),
    ],
)
def test_l8_run_failures_are_exit_2_with_a_clear_reason(dry, tmp_path, capsys, scenario, needle):
    args = [
        "run",
        "--session",
        "1",
        "--contract",
        str(dry.contract),
        "--manifest",
        str(dry.l8_manifest),
        "--out-root",
        str(tmp_path),
        "--dry-run",
        "--dry-run-scenario",
        scenario,
    ]
    assert main_l8(args, script=SCRIPTS / "l8.py") == 2
    assert needle in capsys.readouterr().out


@pytest.mark.parametrize(
    "scenario,code", [("pass", 0), ("regress", 1), ("residency", 1), ("memory", 2), ("ac_offline", 2)]
)
def test_l10_run_reaches_every_exit_code(dry, tmp_path, scenario, code):
    args = ["run", "--session", "1", *bound_args(dry, dry.l10_manifest, tmp_path, scenario)]
    assert main_l10(args, script=SCRIPTS / "l10.py") == code
    slots = sorted(tmp_path.glob("L10-session1-*/slot-*.json"))
    assert len(slots) == 4 and all(json.loads(p.read_text())["label"] == FAKE_LABEL for p in slots)


@pytest.fixture(scope="module")
def l10_runs(dry, tmp_path_factory):
    """Five clean fake L10 sessions (20 slots), shared by the aggregate tests."""
    out = tmp_path_factory.mktemp("l10-runs")
    for session in range(1, 6):
        args = ["run", "--session", str(session), *bound_args(dry, dry.l10_manifest, out)]
        assert main_l10(args, script=SCRIPTS / "l10.py") == 0
    return out


def test_l10_aggregate_passes_twenty_clean_fake_slots(dry, l10_runs, tmp_path):
    out = tmp_path / "l10.json"
    args = [
        "aggregate",
        "--l10-dir",
        str(l10_runs),
        "--out",
        str(out),
        *bound_args(dry, dry.l10_manifest, tmp_path),
    ]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 0
    report = json.loads(out.read_text())["report"]
    assert report["verdict"] == "PASS" and report["false_blocks"] == 0 and report["valid_runs"] == 20


def gross(dry, tmp_path, *argv, scenario="pass", candidates=None):
    candidates = candidates or dry.dir / "candidates-gross.json"
    args = [*argv, "--candidates", str(candidates), *bound_args(dry, dry.gross_manifest, tmp_path, scenario)]
    return main_l9_gross(args, script=SCRIPTS / "l9_gross.py")


@pytest.mark.parametrize("scenario,code", [("dose_no_effect", 0), ("pass", 1), ("ac_offline", 2)])
def test_l9_gross_detection_reaches_every_exit_code(dry, tmp_path, scenario, code):
    assert gross(dry, tmp_path, "detect", "--round", "1", scenario=scenario) == code
    round_doc = json.loads(next(tmp_path.glob("L9-gross-round1-*/round.json")).read_text())
    assert round_doc["slots"] == {"num_gpu=24": {0: "not_caught", 1: "caught", 2: "INCOMPLETE"}[code]}


def test_l9_gross_full_pipeline_and_exit_2_slots_are_incomplete(dry, tmp_path):
    for pair in range(1, 6):
        assert gross(dry, tmp_path, "calibrate", "--dose", "num_gpu=24", "--pair", str(pair)) == 0
    for round_ in range(1, 6):
        assert gross(dry, tmp_path, "detect", "--round", str(round_)) == 1
    out = tmp_path / "l9.json"
    assert gross(dry, tmp_path, "aggregate", "--l9-dir", str(tmp_path), "--out", str(out)) == 0
    row = json.loads(out.read_text())["report"]["rows"][0]
    assert (
        row["verdict"] == "PASS" and row["caught"] == 5 and row["median_d"] == pytest.approx(20.0, abs=0.01)
    )
    # Ruling 1: an exit-2 round 5 makes the dose row INCOMPLETE; that slot is never caught.
    for path in tmp_path.glob("L9-gross-round5-*"):
        for item in path.iterdir():
            item.unlink()
        path.rmdir()
    assert gross(dry, tmp_path, "detect", "--round", "5", scenario="ac_offline") == 2
    assert gross(dry, tmp_path, "aggregate", "--l9-dir", str(tmp_path), "--out", str(out)) == 2
    row = json.loads(out.read_text())["report"]["rows"][0]
    assert row["verdict"] == "INCOMPLETE" and row["slots"][4] == "INCOMPLETE" and row["caught"] == 4


def test_l9_sensitivity_is_its_own_runner_and_incomplete_while_unbound(dry, tmp_path, capsys):
    gross_candidates = dry.dir / "candidates-gross.json"
    manifest = tmp_path / "manifest.json"
    assert (
        setup(
            "manifest",
            "--experiment",
            "L9-sensitivity",
            "--binding",
            str(dry.binding),
            "--candidates",
            str(gross_candidates),
            "--dry-run",
            "--out",
            str(manifest),
        )
        == 0
    )
    args = [
        "detect",
        "--round",
        "1",
        "--candidates",
        str(gross_candidates),
        *bound_args(dry, manifest, tmp_path),
    ]
    assert main_l9_sensitivity(args, script=SCRIPTS / "l9_sensitivity.py") == 2
    assert "INCOMPLETE: no L9 sensitivity candidate is bound" in capsys.readouterr().out
    assert not list(tmp_path.glob("L9-*"))  # Nothing ran.
    # The gross runner never reads sensitivity candidates (and its manifest pins its own candidates).
    assert (
        gross(dry, tmp_path, "detect", "--round", "1", candidates=dry.dir / "candidates-sensitivity.json")
        == 2
    )


@pytest.mark.parametrize("scenario,code", [("dose_no_effect", 0), ("pass", 1), ("timeout", 2)])
def test_l9_sensitivity_runner_reaches_every_exit_code_with_a_fake_bound_candidate(
    dry, tmp_path, scenario, code
):
    candidates = dry.dir / "candidates-sensitivity.json"
    args = [
        "detect",
        "--round",
        "1",
        "--candidates",
        str(candidates),
        *bound_args(dry, dry.sensitivity_manifest, tmp_path, scenario),
    ]
    assert main_l9_sensitivity(args, script=SCRIPTS / "l9_sensitivity.py") == code


def test_hash_binding_refuses_changed_files_contracts_and_hand_typed_b(dry, tmp_path, capsys):
    manifest = json.loads(dry.l10_manifest.read_text())
    changed = tmp_path / "changed.json"
    changed.write_text(
        json.dumps(manifest | {"files": manifest["files"] | {"scripts/perf/l10.py": "0" * 64}})
    )
    assert (
        main_l10(["run", "--session", "1", *bound_args(dry, changed, tmp_path)], script=SCRIPTS / "l10.py")
        == 2
    )
    assert "file hash differs: scripts/perf/l10.py" in capsys.readouterr().out

    other = tmp_path / "other.json"
    other.write_text(json.dumps(manifest | {"contract_sha256": "0" * 64}))
    assert (
        main_l10(["run", "--session", "1", *bound_args(dry, other, tmp_path)], script=SCRIPTS / "l10.py") == 2
    )
    assert "manifest contract_sha256 differs" in capsys.readouterr().out

    # A hand-typed B: no flag exists, and an edited binding fails against the L8 provenance and run files.
    with pytest.raises(SystemExit) as caught:
        main_l10(
            ["run", "--session", "1", "--baseline", "70", *bound_args(dry, dry.l10_manifest, tmp_path)],
            script=SCRIPTS / "l10.py",
        )
    assert caught.value.code == 2
    binding = json.loads(dry.binding.read_text())
    edited = replace(PerfContract.from_snapshot(binding["bound_contract_snapshot"]), baseline_decode_tps=50.0)
    forged = tmp_path / "forged-binding.json"
    forged.write_text(json.dumps(binding | {"bound_contract_snapshot": edited.to_snapshot()}))
    forged_manifest = tmp_path / "forged-manifest.json"
    # Even a manifest written for the forgery does not help.
    assert (
        setup(
            "manifest",
            "--experiment",
            "L10",
            "--binding",
            str(forged),
            "--dry-run",
            "--out",
            str(forged_manifest),
        )
        == 0
    )
    args = [
        "run",
        "--session",
        "1",
        "--binding",
        str(forged),
        "--l8-dir",
        str(dry.runs),
        "--manifest",
        str(forged_manifest),
        "--out-root",
        str(tmp_path),
        "--dry-run",
    ]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    assert "not the registered median" in capsys.readouterr().out
    assert not list(tmp_path.glob("L10-*"))  # No run started after any refusal.


def test_a_self_consistent_forged_provenance_still_fails_against_the_l8_run_files(dry, tmp_path, capsys):
    from ledger.perf_evidence import BASELINE_BINDING_PREFIX, document_sha256

    binding = json.loads(dry.binding.read_text())
    provenance = binding["baseline_provenance"]
    forged = provenance | {"runs": [r | {"attempt_rates": [50.0, 50.0, 50.0]} for r in provenance["runs"]]}
    contract = replace(
        PerfContract.from_snapshot(binding["bound_contract_snapshot"]),
        baseline_decode_tps=50.0,
        binding_reference=BASELINE_BINDING_PREFIX + document_sha256(forged),
    )
    path, manifest = tmp_path / "forged.json", tmp_path / "manifest.json"
    path.write_text(
        json.dumps(
            binding | {"baseline_provenance": forged, "bound_contract_snapshot": contract.to_snapshot()}
        )
    )
    assert (
        setup("manifest", "--experiment", "L10", "--binding", str(path), "--dry-run", "--out", str(manifest))
        == 0
    )
    args = [
        "run",
        "--session",
        "1",
        "--binding",
        str(path),
        "--l8-dir",
        str(dry.runs),
        "--manifest",
        str(manifest),
        "--out-root",
        str(tmp_path),
        "--dry-run",
    ]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    assert "provenance runs differ from the hash-listed L8 run files" in capsys.readouterr().out


def test_real_mode_refuses_the_fake_contract_and_dry_run_refuses_a_real_one(dry, tmp_path):
    args = [
        "run",
        "--session",
        "1",
        "--contract",
        str(dry.contract),
        "--manifest",
        str(dry.l8_manifest),
        "--out-root",
        str(tmp_path),
    ]
    assert main_l8(args, script=SCRIPTS / "l8.py") == 2  # No --dry-run with the FAKE contract.
    real = tmp_path / "real.json"
    real.write_text(json.dumps(PerfContract().to_snapshot()))
    args = [
        "run",
        "--session",
        "1",
        "--contract",
        str(real),
        "--manifest",
        str(dry.l8_manifest),
        "--out-root",
        str(tmp_path),
        "--dry-run",
    ]
    assert main_l8(args, script=SCRIPTS / "l8.py") == 2
    assert not list(tmp_path.glob("L8-*"))


def test_dry_run_outputs_are_never_accepted_as_real_evidence(dry, db_url):
    """A FAKE run/record and a marker-stripped record are refused; a separately repinned
    synthetic contract still cannot decide a real contract's frozen run."""
    document = json.loads(next(dry.runs.glob("L8-session1-*/run-1.json")).read_text())
    assert "record" not in document
    fake = document["fake_record_not_importable"]
    _, key = make_project(db_url, "perf-fake-import", label="reviewer")
    headers = {"Authorization": f"Bearer {key}"}
    with make_client(db_url, cold_start_min_samples=0) as client:
        assert client.post("/v1/perf/records", headers=headers, json=document).status_code == 422
        assert client.post("/v1/perf/records", headers=headers, json=fake).status_code == 422
        proposal = client.post("/v1/perf/records", headers=headers, json=perf_payload(propose=True)).json()
        promote = {"expected_behaviour": "SYNTHETIC contract", "reason": "CORRECTNESS ONLY"}
        response = client.post(f"/v1/perf/cases/{proposal['case_id']}/promote", headers=headers, json=promote)
        assert response.status_code == 200
        run = client.post("/v1/perf/runs", headers=headers, json={}).json()
        stripped = fake | {"source": "owner", "artifacts": [{"uri": "stripped://marker", "sha256": "e" * 64}]}
        assert client.post("/v1/perf/records", headers=headers, json=stripped).status_code == 422
        stripped = importable(stripped)
        stripped["run_id"] = run["id"]
        got = client.post("/v1/perf/records", headers=headers, json=stripped).json()
        assert got["decision"]["exit_code"] == 2 and "contract_mismatch" in got["decision"]["reasons"]


# Owner ruling: promotion path ----------------------------------------------------
def importable(record):
    """API-only synthetic fixture: replace the now-forbidden fake identity and NUL artifact.
    Rehash the snapshot/evidence together. This is invented correctness data, never real evidence.
    The runner outputs remain untouched; provenance still refers to the original fake L8 files."""
    sha = record["artifacts"][0]["sha256"]
    contract = replace(
        PerfContract.from_snapshot(record["contract_snapshot"]),
        ollama_version="SYNTHETIC-API-ONLY",
        ollama_client_version="SYNTHETIC-API-ONLY",
        model_digest=hashlib.sha256(b"SYNTHETIC-API-ONLY model").hexdigest(),
    )
    return record | {
        "contract_snapshot": contract.to_snapshot(),
        "evidence": record["evidence"] | {"contract_sha256": contract.sha256},
        "artifacts": [{"uri": "correctness://synthetic-api-only", "sha256": sha}],
    }


def test_promotion_path_l8_measurement_only_then_first_bound_run_proposes(dry, tmp_path, db_url):
    from ledger.perf_evidence import document_sha256

    binding = json.loads(dry.binding.read_text())
    l8_doc = json.loads(next(dry.runs.glob("L8-session1-*/run-1.json")).read_text())
    l8 = importable(l8_doc["fake_record_not_importable"])
    assert (
        gross(dry, tmp_path, "detect", "--round", "1") == 1
    )  # The first bound-contract runs (fake L9 gross).
    round_dir = next(tmp_path.glob("L9-gross-round1-*"))
    control = json.loads((round_dir / "control-before.json").read_text())
    dose = json.loads(next(round_dir.glob("dose-*.json")).read_text())
    assert "fake_proposal_not_importable" not in dose  # A dose contract is never the frozen contract.
    proposal = importable(control["fake_proposal_not_importable"])
    assert proposal["propose"] is True and proposal["baseline_provenance"] == binding["baseline_provenance"]
    # The provenance points at the hash-listed L8 run files.
    assert proposal["baseline_provenance"]["l8_manifest_sha256"] == document_sha256(
        binding["l8_run_manifest"]
    )
    after = json.loads((round_dir / "control-after.json").read_text())

    _, key = make_project(db_url, "perf-promotion", label="reviewer")
    headers = {"Authorization": f"Bearer {key}"}
    with make_client(db_url, cold_start_min_samples=0) as client:
        # Check proposal validity before importing this evidence hash. Afterwards a different
        # payload for the same evidence is correctly refused as a duplicate (409) first.
        l8_proposal = l8 | {"propose": True, "baseline_provenance": binding["baseline_provenance"]}
        assert client.post("/v1/perf/records", headers=headers, json=l8_proposal).status_code == 422  # No B.
        stored = client.post("/v1/perf/records", headers=headers, json=l8)  # L8: measurement only.
        assert stored.status_code == 201, stored.text
        assert (
            stored.json()["decision"]["reasons"] == ["contract_unbound"] and stored.json()["case_id"] is None
        )
        response = client.post("/v1/perf/records", headers=headers, json=proposal)
        assert response.status_code == 201, response.text
        got = response.json()
        assert got["decision"]["exit_code"] == 0 and got["case_id"]
        case = client.get(f"/v1/perf/cases/{got['case_id']}", headers=headers).json()
        assert case["contract_sha256"] == proposal["contract_snapshot"]["contract_sha256"]
        assert case["snapshot"]["baseline_provenance"] == binding["baseline_provenance"]
        promote = {
            "expected_behaviour": "FAKE bound contract (correctness only)",
            "reason": "CORRECTNESS ONLY",
        }
        response = client.post(f"/v1/perf/cases/{got['case_id']}/promote", headers=headers, json=promote)
        assert response.status_code == 200, response.text
        run = client.post("/v1/perf/runs", headers=headers, json={}).json()
        later = importable(after["fake_record_not_importable"]) | {"run_id": run["id"]}
        assert (
            client.post("/v1/perf/records", headers=headers, json=later).json()["decision"]["exit_code"] == 0
        )
        assert client.get(f"/v1/perf/runs/{run['id']}", headers=headers).json()["state"] == "passed"
        second = importable(after["fake_proposal_not_importable"])
        assert (
            client.post("/v1/perf/records", headers=headers, json=second).status_code == 409
        )  # One case only.


# Item 2: GPU loop smoke ---------------------------------------------------------------
SMOKE_CHILD = (
    "import datetime, sys, time\n"
    "print('timestamp, pstate, clocks.current.sm [MHz], clocks.current.memory [MHz], power.draw [W], '\n"
    "      'temperature.gpu, memory.used [MiB], memory.total [MiB], clocks_event_reasons.active, '\n"
    "      'utilization.gpu [%]', flush=True)\n"
    "for _ in range(40):\n"
    "    stamp = datetime.datetime.now().strftime('%Y/%m/%d %H:%M:%S.%f')[:-3]\n"
    "    print(stamp + ', P8, 210 MHz, 405 MHz, 1.53 W, 34, 630 MiB, 6141 MiB, 0x0000000000000001, 2 %',"
    " flush=True)\n"
    "    time.sleep(0.25)\n"
    "time.sleep(60)\n"
)


def smoke_popen(argv):
    """A python child stands in for nvidia-smi in tests; the owner's command runs the real one."""
    from ledger.perf_loop import _popen

    return _popen((sys.executable, "-c", SMOKE_CHILD))


def test_gpu_smoke_command_reports_and_is_never_evidence(tmp_path, capsys):
    args = ["gpu-smoke", "--seconds", "3", "--out-root", str(tmp_path)]
    code = main_setup(args, script=SCRIPTS / "setup.py", popen=smoke_popen)
    out = capsys.readouterr().out
    assert code == 0, out
    assert "samples:" in out and "max gap:" in out and "stall/failure: None" in out and "verdict: OK" in out
    written = json.loads(next(tmp_path.glob("gpu-smoke-*/gpu-smoke.json")).read_text())
    assert written["fake"] is True and "NOT EVIDENCE" in written["label"] and "evidence" not in written
    assert written["report"]["samples"] >= 8


def test_gpu_smoke_refuses_tracked_paths(tmp_path, capsys):
    assert (
        main_setup(["gpu-smoke", "--seconds", "1", "--out-root", str(tmp_path)], script=SCRIPTS / "setup.py")
        == 2
    )
    assert "smoke output goes only under" in capsys.readouterr().out


# Item 3: bounded waits ------------------------------------------------------------------
def test_waits_are_recorded_before_the_monitored_span(dry):
    document = json.loads(next(dry.runs.glob("L8-session1-*/run-2.json")).read_text())
    waits, marks = document["meta"]["waits"], document["meta"]["marks"]
    assert set(waits) == {"cooldown", "unload_absence", "vram_settle"}
    # The pre-run cool wait (Amendment 6, PROPOSED) now cools run 2 before it starts.
    assert waits["cooldown"]["seconds"] == 0 and waits["cooldown"]["max_s"] == 600.0
    assert document["intercool"]["ended_at"] <= waits["cooldown"]["started_at"]
    assert waits["unload_absence"]["max_s"] == waits["vram_settle"]["max_s"] == 30.0
    assert not any(w["timed_out"] for w in waits.values())
    assert max(w["ended_at"] for w in waits.values()) <= marks["monitor_start"] < marks["load_started_at"]


@pytest.mark.parametrize(
    "scenario,wait,reason",
    [
        ("preload_vram", "vram_settle", "vram_settle_timeout"),
        ("no_unload", "unload_absence", "unload_absence_timeout"),
    ],
)
def test_a_wait_timeout_is_exit_2_and_recorded(dry, tmp_path, scenario, wait, reason):
    args = [
        "run",
        "--session",
        "1",
        "--contract",
        str(dry.contract),
        "--manifest",
        str(dry.l8_manifest),
        "--out-root",
        str(tmp_path),
        "--dry-run",
        "--dry-run-scenario",
        scenario,
    ]
    assert main_l8(args, script=SCRIPTS / "l8.py") == 2
    # no_unload only bites once a model is loaded, i.e. in run 2; the other scenarios fail run 1.
    documents = [json.loads(p.read_text()) for p in sorted(tmp_path.glob("L8-session1-*/run-*.json"))]
    document = next(d for d in documents if d["meta"].get("waits", {}).get(wait, {}).get("timed_out"))
    assert reason in document["decision"]["reasons"] and document["decision"]["exit_code"] == 2
    assert document["evidence"] is None and document["requests"] == []  # Nothing monitored or scored.


def test_l8_waits_for_a_cool_unloaded_gpu_before_each_run(dry):
    """Amendment 6 (PROPOSED): unload, then hold <= 38 C for 60 s before each run; run 2 waits."""
    for session in dry.runs.glob("L8-session*-*"):
        one, two = (json.loads((session / f"run-{n}.json").read_text())["intercool"] for n in (1, 2))
        for record in (one, two):
            assert record["timed_out"] is False and record["unload"]["done_reason"] == "unload"
            assert (record["target_c"], record["hold_s"], record["poll_s"], record["max_s"]) == (
                38,
                60.0,
                5.0,
                2700.0,
            )
            assert record["series"][-1][1] <= 38 and record["waited_s"] >= 60.0
        assert one["series"][0][1] == 34  # Fake idle: run 1 starts cool, so it waits only the hold.
        assert two["series"][0][1] == 52  # Run 1 just ended under load: run 2 waits it out.
        assert two["waited_s"] > one["waited_s"]


@pytest.mark.parametrize("scenario", ["never_cool", "hot_start"])
def test_l8_never_cooling_excludes_each_run_before_any_decode(dry, tmp_path, capsys, scenario):
    args = [
        "run",
        "--session",
        "1",
        "--contract",
        str(dry.contract),
        "--manifest",
        str(dry.l8_manifest),
        "--out-root",
        str(tmp_path),
        "--dry-run",
        "--dry-run-scenario",
        scenario,
    ]
    assert main_l8(args, script=SCRIPTS / "l8.py") == 2
    (out,) = tmp_path.glob("L8-session1-*")
    for n in (1, 2):
        document = json.loads((out / f"run-{n}.json").read_text())
        assert document["intercool"]["timed_out"] is True
        assert document["summary"]["valid"] is False and document["summary"]["reasons"] == [
            "gpu_cool_timeout"
        ]
        assert document["decision"]["exit_code"] == 2 and document["decision"]["reasons"] == [
            "gpu_cool_timeout"
        ]
        assert document["requests"] == [] and document["evidence"] is None and document["meta"] == {}
        assert not (
            out / f"run-{n}.journal.jsonl"
        ).exists()  # The run never started: no telemetry, no decode.
    assert "gpu_cool_timeout" in capsys.readouterr().out


@pytest.mark.parametrize(
    "check",
    ["guard", "timeout"],
)
def test_the_in_run_cooldown_still_guards_a_run_whose_pre_run_wait_is_bypassed(
    dry, tmp_path, capsys, monkeypatch, check
):
    """Amendment 7 gives L10 the pre-run wait. If that wait were bypassed (a hot GPU reported as cool), the
    in-run cooldown still times out and the registered 40 C start guard still fires: no guard relies on it."""
    from ledger.perf_runners import Session

    bypassed = {"timed_out": False, "waited_s": 0.0, "series": [[0.0, 45]], "bypassed_in_test": True}
    monkeypatch.setattr(Session, "cool", lambda self, contract: dict(bypassed))
    args = ["run", "--session", "1", *bound_args(dry, dry.l10_manifest, tmp_path, "hot_start")]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    if check == "guard":
        assert "[gpu_start_temperature_high]" in capsys.readouterr().out
        return
    document = json.loads(next(tmp_path.glob("L10-session1-*/slot-1.json")).read_text())
    assert document["meta"]["waits"]["cooldown"]["timed_out"] is True
    assert "cooldown_timeout" in document["decision"]["reasons"] and document["decision"]["exit_code"] == 2
    assert document["evidence"] is None and document["requests"] == []
    assert document["intercool"]["bypassed_in_test"] is True


# Amendment 7: the pre-run cool wait before every L9, L10 and calibration run ----------------------
def _time_out_call(monkeypatch, k):
    """Force only the k-th pre-run wait of the command to time out; every other wait runs for real."""
    from ledger.perf_runners import Session

    original, calls = Session.cool, {"n": 0}

    def cool(self, contract):
        record = original(self, contract)
        calls["n"] += 1
        if calls["n"] == k:
            record = record | {"timed_out": True}
        return record

    monkeypatch.setattr(Session, "cool", cool)
    return calls


def _l9_args(dry, tmp_path, *command):
    return [
        *command,
        "--candidates",
        str(dry.dir / "candidates-gross.json"),
        *bound_args(dry, dry.gross_manifest, tmp_path),
    ]


def _assert_cooled(document):
    record = document["intercool"]
    assert record["timed_out"] is False and record["unload"]["done_reason"] == "unload"
    assert record["series"][-1][1] <= 38 and record["waited_s"] >= 60.0


def _assert_excluded(document):
    assert document["intercool"]["timed_out"] is True
    assert document["decision"]["exit_code"] == 2 and document["decision"]["reasons"] == ["gpu_cool_timeout"]
    assert document["requests"] == [] and document["evidence"] is None and document["telemetry"] is None


def test_l10_waits_before_every_slot(dry, tmp_path):
    assert (
        main_l10(
            ["run", "--session", "1", *bound_args(dry, dry.l10_manifest, tmp_path)], script=SCRIPTS / "l10.py"
        )
        == 0
    )
    (out,) = tmp_path.glob("L10-session1-*")
    for slot in range(1, 5):
        _assert_cooled(json.loads((out / f"slot-{slot}.json").read_text()))


@pytest.mark.parametrize("k", [1, 3])
def test_l10_a_timed_out_wait_excludes_only_that_slot(dry, tmp_path, monkeypatch, k):
    calls = _time_out_call(monkeypatch, k)
    args = ["run", "--session", "1", *bound_args(dry, dry.l10_manifest, tmp_path)]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    assert calls["n"] == 4  # The command went on to every slot.
    (out,) = tmp_path.glob("L10-session1-*")
    for slot in range(1, 5):
        document = json.loads((out / f"slot-{slot}.json").read_text())
        if slot == k:
            _assert_excluded(document)
            assert not (out / f"slot-{slot}.journal.jsonl").exists()
        else:
            _assert_cooled(document)
            assert document["decision"]["exit_code"] == 0


def test_l9_detect_waits_before_every_run(dry, tmp_path):
    assert (
        main_l9_gross(_l9_args(dry, tmp_path, "detect", "--round", "1"), script=SCRIPTS / "l9_gross.py") == 1
    )  # The fake dose is caught (exit 1); every run, controls included, was cooled first.
    (out,) = tmp_path.glob("L9-gross-round1*")
    documents = [json.loads(p.read_text()) for p in sorted(out.glob("*.json")) if p.name != "round.json"]
    assert {"control-before.json", "control-after.json"} <= {p.name for p in out.glob("*.json")}
    assert len(documents) >= 3
    for document in documents:
        _assert_cooled(document)


@pytest.mark.parametrize("k,which", [(1, "control-before"), (2, "dose"), (-1, "control-after")])
def test_l9_detect_a_timed_out_wait_excludes_only_that_run(dry, tmp_path, monkeypatch, k, which):
    runs = 2 + len(json.loads((dry.dir / "candidates-gross.json").read_text())["candidates"])
    calls = _time_out_call(monkeypatch, runs if k == -1 else k)
    args = _l9_args(dry, tmp_path, "detect", "--round", "1")
    assert main_l9_gross(args, script=SCRIPTS / "l9_gross.py") == 2
    assert calls["n"] == runs  # The round went on to every run.
    (out,) = tmp_path.glob("L9-gross-round1*")
    documents = {p.name: json.loads(p.read_text()) for p in out.glob("*.json") if p.name != "round.json"}
    excluded = [name for name, d in documents.items() if d["intercool"]["timed_out"]]
    assert len(excluded) == 1 and excluded[0].startswith(which)
    for name, document in documents.items():
        (_assert_excluded if name in excluded else _assert_cooled)(document)
    outcome = json.loads((out / "round.json").read_text())
    if which.startswith("control"):
        # Amendment 7 §6.2, confirmed in detection_round: a missing control makes the round unattributable.
        assert outcome["attributable"] is False and set(outcome["slots"].values()) == {"INCOMPLETE"}
    else:
        assert "INCOMPLETE" in outcome["slots"].values()


def test_l9_calibrate_waits_before_each_attempt_and_a_timeout_excludes_only_that_attempt(
    dry, tmp_path, monkeypatch
):
    dose = json.loads((dry.dir / "candidates-gross.json").read_text())["candidates"][0]["name"]
    args = _l9_args(dry, tmp_path / "ok", "calibrate", "--dose", dose, "--pair", "1")
    assert main_l9_gross(args, script=SCRIPTS / "l9_gross.py") == 0
    (out,) = (tmp_path / "ok").glob("L9-gross-calibration-*")
    for role in ("B", "C"):
        _assert_cooled(json.loads((out / f"attempt-{role}.json").read_text()))
    calls = _time_out_call(monkeypatch, 1)
    args = _l9_args(dry, tmp_path / "hot", "calibrate", "--dose", dose, "--pair", "1")
    assert main_l9_gross(args, script=SCRIPTS / "l9_gross.py") == 2
    assert calls["n"] == 2
    (out,) = (tmp_path / "hot").glob("L9-gross-calibration-*")
    first, second = (json.loads((out / f"attempt-{r}.json").read_text()) for r in ("B", "C"))  # Pair 1 is BC.
    _assert_excluded(first)
    assert first["calibration"]["valid"] is False
    _assert_cooled(second)
    assert second["calibration"]["valid"] is True


# Amendment 7 §7.1: an L10 replacement session, chosen with --sessions -------------------------------
def _l10_with_replacement(l10_runs, root):
    """Copy the clean fake sessions, spoil session 3 with a cool-timeout slot and add its replacement,
    labelled 3, run five hours after session 5 ended."""
    from datetime import datetime, timedelta

    runs = copy_runs(l10_runs, root / "l10-runs")
    original = next(runs.glob("L10-session3-*"))
    replacement = copy_runs(original, runs / "L10-session3-99991231T000000000000Z")
    slot = json.loads((original / "slot-2.json").read_text())
    slot["decision"] |= {"exit_code": 2, "reasons": ["gpu_cool_timeout"], "run_median_rate": None}
    (original / "slot-2.json").write_text(json.dumps(slot))
    five = json.loads(next(runs.glob("L10-session5-*/session.json")).read_text())
    start = datetime.fromisoformat(five["ended_utc"]) + timedelta(hours=5)
    doc = json.loads((replacement / "session.json").read_text())
    doc |= {
        "started_utc": start.isoformat(),
        "ended_utc": (start + timedelta(hours=1)).isoformat(),
        "boot_time": (start - timedelta(minutes=10)).isoformat(),
        "rebooted": True,
    }
    (replacement / "session.json").write_text(json.dumps(doc))
    # In time order session 4 now follows session 2, across the boot that came before the original session 3,
    # so its truthful declaration is "rebooted" (the check compares neighbours in time order).
    four = next(runs.glob("L10-session4-*/session.json"))
    four.write_text(json.dumps(json.loads(four.read_text()) | {"rebooted": True}))
    counted = sorted(p.name for p in runs.glob("L10-session*") if p.is_dir() and p != original)
    return runs, original.name, counted


def test_l10_replacement_session_is_counted_only_when_named(dry, l10_runs, tmp_path, capsys):
    runs, original, counted = _l10_with_replacement(l10_runs, tmp_path)
    out = tmp_path / "l10.json"
    base = [
        "aggregate",
        "--l10-dir",
        str(runs),
        "--out",
        str(out),
        *bound_args(dry, dry.l10_manifest, tmp_path),
    ]
    assert main_l10(base, script=SCRIPTS / "l10.py") == 2  # Both session-3 folders: the layout check fails.
    assert "L10 needs sessions 1-5 with slots 1-4 each" in json.loads(out.read_text())["report"]["problems"]
    named = [*base, "--sessions", *counted]
    code = main_l10(named, script=SCRIPTS / "l10.py")
    report = json.loads(out.read_text())["report"]
    assert code == 0, (report["problems"], capsys.readouterr().out[-800:])
    assert report["verdict"] == "PASS" and report["valid_runs"] == 20 and report["excluded_cool_timeout"] == 0
    assert report["counted_sessions"] == counted and original not in counted
    assert report["schedule"]["order"] == [1, 2, 4, 5, 3]
    assert [r["session"] for r in report["chronological"]][-4:] == [3, 3, 3, 3]  # Start-time order.
    spoiled = [*base, "--sessions", *[c for c in counted if "9999" not in c], original]
    assert main_l10(spoiled, script=SCRIPTS / "l10.py") == 2
    report = json.loads(out.read_text())["report"]
    assert report["excluded_cool_timeout"] == 1 and report["valid_runs"] == 19
    assert any("replacement L10 session is required" in p for p in report["problems"])


def test_l10_sessions_must_be_l10_folders(dry, l10_runs, tmp_path, capsys):
    args = [
        "aggregate",
        "--l10-dir",
        str(l10_runs),
        "--out",
        str(tmp_path / "x.json"),
        "--sessions",
        "L8-session1-x",
        *bound_args(dry, dry.l10_manifest, tmp_path),
    ]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    assert "is not an L10 session folder" in capsys.readouterr().out


# Amendment 8: boot evidence, explicit counted set, time order -------------------------------------
def _dry_journal(dry, path):
    """A fake `journalctl --list-boots -o json` for the dry sessions: boot A for 1-2, boot B for 3-5."""
    from datetime import datetime, timedelta

    docs = {
        int(p.parent.name.split("-")[1][len("session") :]): json.loads(p.read_text())
        for p in dry.runs.glob("L8-session*/session.json")
    }

    def usec(text, hours):
        return round((datetime.fromisoformat(text) + timedelta(hours=hours)).timestamp() * 1_000_000)

    boots = [
        {"index": -1, "boot_id": "aaaa", "first_entry": 0, "last_entry": usec(docs[2]["ended_utc"], 1)},
        {"index": 0, "boot_id": "bbbb", "first_entry": 0, "last_entry": usec(docs[5]["ended_utc"], 1)},
    ]
    path.write_text(json.dumps(boots))
    return sorted(p.name for p in dry.runs.glob("L8-session*") if p.is_dir())


def test_l8_boot_evidence_then_aggregate_over_the_counted_set(dry, tmp_path, capsys):
    folders = _dry_journal(dry, tmp_path / "boots.json")
    common = ["--contract", str(dry.contract), "--manifest", str(dry.l8_manifest), "--dry-run"]
    evidence = tmp_path / "boot-evidence.json"
    args = ["boot-evidence", "--journal", str(tmp_path / "boots.json"), "--l8-dir", str(dry.runs)]
    assert (
        main_l8([*args, "--sessions", *folders, "--out", str(evidence), *common], script=SCRIPTS / "l8.py")
        == 0
    )
    document = json.loads(evidence.read_text())
    assert document["problems"] == [] and len(document["sessions"]) == 5
    assert document["journal_sha256"] == hashlib.sha256((tmp_path / "boots.json").read_bytes()).hexdigest()
    out = capsys.readouterr().out
    assert "booted since previous counted session: first counted session; declared: yes" in out
    assert "booted since previous counted session: yes; declared: yes" in out  # Session 3.
    binding = tmp_path / "binding.json"
    agg = ["aggregate", "--l8-dir", str(dry.runs), "--out", str(binding), "--sessions", *folders]
    assert main_l8([*agg, "--boot-evidence", str(evidence), *common], script=SCRIPTS / "l8.py") == 0
    report = json.loads(binding.read_text())["report"]
    assert report["verdict"] == "PASS" and report["schedule"]["disclosures"] == []
    assert (
        report["counted_sessions"] == folders
        and report["boot_evidence"]["sha256"] == hashlib.sha256(evidence.read_bytes()).hexdigest()
    )
    assert report["schedule"]["rebooted_counted"] == {
        "1": True,
        "2": False,
        "3": True,
        "4": False,
        "5": False,
    }


def test_l8_aggregate_counts_only_the_named_folders(dry, tmp_path, capsys):
    runs = copy_runs(dry.runs, tmp_path / "l8-runs")
    extra = next(runs.glob("L8-session4-*"))
    copy_runs(extra, runs / "L8-session4-99999999T000000000000Z")  # An excluded attempt left in the folder.
    common = ["--contract", str(dry.contract), "--manifest", str(dry.l8_manifest), "--dry-run"]
    out = tmp_path / "binding.json"
    assert (
        main_l8(["aggregate", "--l8-dir", str(runs), "--out", str(out), *common], script=SCRIPTS / "l8.py")
        == 2
    )
    counted = sorted(p.name for p in dry.runs.glob("L8-session*") if p.is_dir())
    agg = ["aggregate", "--l8-dir", str(runs), "--out", str(out), "--sessions", *counted, *common]
    assert main_l8(agg, script=SCRIPTS / "l8.py") == 0
    binding = json.loads(out.read_text())
    assert binding["report"]["verdict"] == "PASS" and len(binding["l8_run_manifest"]["files"]) == 10
    assert all(name.split("/")[0] in counted for name in binding["l8_run_manifest"]["files"])


@pytest.mark.parametrize("problem", ["no_sessions", "unknown_folder", "twice"])
def test_l8_aggregate_refuses_an_unclear_counted_set(dry, tmp_path, capsys, problem):
    folders = sorted(p.name for p in dry.runs.glob("L8-session*") if p.is_dir())
    common = ["--contract", str(dry.contract), "--manifest", str(dry.l8_manifest), "--dry-run"]
    agg = ["aggregate", "--l8-dir", str(dry.runs), "--out", str(tmp_path / "b.json")]
    if problem == "no_sessions":
        (tmp_path / "e.json").write_text("{}")
        agg += ["--boot-evidence", str(tmp_path / "e.json")]
    elif problem == "unknown_folder":
        agg += ["--sessions", *folders[:4], "L8-session5-nope"]
    else:
        agg += ["--sessions", *folders, folders[0]]
    assert main_l8([*agg, *common], script=SCRIPTS / "l8.py") == 2
    assert "REFUSED" in capsys.readouterr().out and not (tmp_path / "b.json").exists()


def test_linux_boot_identity_reads_btime_and_boot_id(tmp_path):
    from ledger.perf_runners import linux_boot_identity

    stat, boot_id = tmp_path / "stat", tmp_path / "boot_id"
    stat.write_text("cpu  1 2 3\nbtime 1795855836\nprocesses 9\n")
    boot_id.write_text("4e9a1b2c-3d4e-5f60-7182-93a4b5c6d7e8\n")
    assert linux_boot_identity(stat, boot_id) == (
        "2026-11-28T08:50:36+00:00",
        "4e9a1b2c3d4e5f60718293a4b5c6d7e8",
    )
    assert linux_boot_identity(tmp_path / "missing", tmp_path / "missing") == (None, None)


# Pins: every mismatch refuses before any request ------------------------------------------
@pytest.mark.parametrize(
    "change,reason",
    [
        ({"prompt_manifest_sha256": "0" * 64}, "prompt_manifest_mismatch"),
        ({"client_config_sha256": "0" * 64}, "client_config_changed"),
        ({"model_export_sha256": "0" * 64}, "model_export_changed"),
        ({"ollama_version": "0.35.1"}, "server_version_changed"),
        ({"model_digest": "0" * 64}, "model_digest_changed"),
        ({"ollama_client_version": "0.35.1"}, "client_version_changed"),
    ],
)
def test_pin_mismatch_refuses_before_any_request(change, reason):
    from ledger.perf_preflight import client_config_sha256

    contract = replace(fake_contract(), **change)
    if "client_config_sha256" not in change:
        contract = replace(contract, client_config_sha256=client_config_sha256(contract))
    capture = dry_capture(contract)
    assert reason in capture.infra and capture.requests == [] and capture.evidence is None
    assert gate_result(capture)["decision"]["exit_code"] == 2


def dry_capture(contract, *, wrap_handler=None, wrap_runner=None):
    """One dry run_once on the fake server, optionally with one endpoint or command replaced."""
    from datetime import datetime

    from ledger.perf_fake import ZONE, Scenario, VirtualEnv
    from ledger.perf_preflight import fake_checklist
    from ledger.perf_protocol import run_once

    start = datetime(2026, 11, 2, 9, 0, tzinfo=ZONE)
    venv = VirtualEnv(contract, Scenario(), utc_start=start, boot_time=start)
    if wrap_handler is not None:
        venv.handler = wrap_handler(venv.handler)
    if wrap_runner is not None:
        venv.runner = wrap_runner(venv.runner)
    return run_once(venv.environment(contract, fake_checklist(contract, rebooted=True), None))


# Checks that were untested in round 2 -------------------------------------------------------
def copy_runs(source, target):
    """The JSON outputs only; aggregates and verify_baseline never read the journals."""
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("*.jsonl"))
    return target


@pytest.mark.parametrize("change", ["missing", "changed"])
def test_verify_baseline_refuses_a_missing_or_changed_l8_run_file(dry, tmp_path, capsys, change):
    l8 = copy_runs(dry.runs, tmp_path / "l8-runs")
    target = next(l8.glob("L8-session2-*/run-1.json"))
    name = target.relative_to(l8).as_posix()
    if change == "missing":
        target.unlink()
    else:  # Same JSON, different bytes: only the file hash can tell.
        target.write_bytes(target.read_bytes() + b"\n")
    args = ["run", "--session", "1", *bound_args(dry, dry.l10_manifest, tmp_path, l8_dir=l8)]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    assert f"L8 run file missing or changed: {name}" in capsys.readouterr().out
    assert not list(tmp_path.glob("L10-*"))


def flip_fake(path):
    path.write_text(json.dumps(json.loads(path.read_text()) | {"fake": False}))


@pytest.mark.parametrize(
    "change,problem",
    [("duplicate", "duplicate session/run outputs"), ("mixed", "L8 files mix fake/real outputs")],
)
def test_l8_aggregate_refuses_duplicate_or_mixed_run_files(dry, tmp_path, change, problem):
    l8 = copy_runs(dry.runs, tmp_path / "l8-runs")
    session = next(l8.glob("L8-session3-*"))
    if change == "duplicate":
        copy_runs(session, l8 / f"{session.name}-again")
    else:
        flip_fake(session / "run-1.json")
    out = tmp_path / "binding.json"
    args = ["aggregate", "--l8-dir", str(l8), "--out", str(out)]
    args += ["--contract", str(dry.contract), "--manifest", str(dry.l8_manifest), "--dry-run"]
    assert main_l8(args, script=SCRIPTS / "l8.py") == 2
    binding = json.loads(out.read_text())
    assert binding["report"]["verdict"] == "INCOMPLETE" and "bound_contract_snapshot" not in binding
    assert any(problem in p for p in binding["report"]["problems"])


@pytest.mark.parametrize("change", ["duplicate", "mixed"])
def test_l10_aggregate_refuses_duplicate_or_mixed_slot_files(dry, l10_runs, tmp_path, capsys, change):
    l10 = copy_runs(l10_runs, tmp_path / "l10-runs")
    session = next(l10.glob("L10-session2-*"))
    if change == "duplicate":
        copy_runs(session, l10 / f"{session.name}-again")
    else:
        flip_fake(session / "slot-3.json")
    out = tmp_path / "l10.json"
    args = [
        "aggregate",
        "--l10-dir",
        str(l10),
        "--out",
        str(out),
        *bound_args(dry, dry.l10_manifest, tmp_path),
    ]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    if change == "mixed":
        assert "L10 files mix fake/real outputs" in capsys.readouterr().out and not out.exists()
    else:
        report = json.loads(out.read_text())["report"]
        assert report["verdict"] == "INCOMPLETE"
        assert "L10 needs sessions 1-5 with slots 1-4 each" in report["problems"]


def test_l9_aggregate_refuses_duplicate_or_mixed_outputs(dry, tmp_path, capsys):
    assert gross(dry, tmp_path, "detect", "--round", "1") == 1
    assert gross(dry, tmp_path, "detect", "--round", "1") == 1  # The same round twice.
    out = tmp_path / "l9.json"
    aggregate = ("aggregate", "--l9-dir", str(tmp_path), "--out", str(out))
    capsys.readouterr()
    assert gross(dry, tmp_path, *aggregate) == 2
    assert "duplicate rounds or pairs" in capsys.readouterr().out and not out.exists()
    shutil.rmtree(sorted(tmp_path.glob("L9-gross-round1-*"))[1])
    flip_fake(next(tmp_path.glob("L9-gross-round1-*/round.json")))
    assert gross(dry, tmp_path, *aggregate) == 2
    assert "L9-gross files mix fake/real outputs or another contract" in capsys.readouterr().out
    assert not out.exists()


def test_real_runs_refuse_output_outside_scratchpad_before_any_session(tmp_path, capsys):
    real, manifest = tmp_path / "real.json", tmp_path / "real-manifest.json"
    real.write_text(json.dumps(PerfContract().to_snapshot()))
    assert setup("manifest", "--experiment", "L8", "--contract", str(real), "--out", str(manifest)) == 0

    def ask(prompt):  # Reaching the checklist would mean a real session had started.
        raise AssertionError("the owner checklist must never be reached")

    args = ["run", "--session", "1", "--contract", str(real), "--manifest", str(manifest)]
    assert main_l8([*args, "--out-root", str(tmp_path)], script=SCRIPTS / "l8.py", ask=ask) == 2
    assert "real runs write only under" in capsys.readouterr().out
    assert not list(tmp_path.glob("L8-*"))


@pytest.mark.parametrize("edit", ["unknown", "missing"])
def test_a_manifest_with_unknown_or_missing_keys_is_refused(dry, tmp_path, capsys, edit):
    manifest = json.loads(dry.l10_manifest.read_text())
    if edit == "unknown":
        manifest["owner_note"] = "anything"
    else:
        del manifest["candidates_sha256"]  # Its expected value is None, so only the key set can tell.
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    args = ["run", "--session", "1", *bound_args(dry, path, tmp_path)]
    assert main_l10(args, script=SCRIPTS / "l10.py") == 2
    assert "manifest has unknown or missing keys" in capsys.readouterr().out
    assert not list(tmp_path.glob("L10-*"))


def failing_unload(kind):
    def wrap(handler):
        def handle(request):
            body = json.loads(request.content) if request.url.path == "/api/generate" else {}
            if "prompt" not in body and body.get("keep_alive") == 0:
                if kind == "http":
                    return httpx.Response(500, json={"error": "SYNTHETIC unload failure"})
                raise httpx.ConnectError("SYNTHETIC: server went away", request=request)
            return handler(request)

        return handle

    return wrap


@pytest.mark.parametrize(
    "kind,reason", [("http", "unload_http_error"), ("transport", "unload_transport_error")]
)
def test_a_failed_unload_request_is_exit_2_before_any_measurement(kind, reason):
    capture = dry_capture(fake_contract(), wrap_handler=failing_unload(kind))
    assert reason in capture.infra and capture.requests == [] and capture.evidence is None
    assert "unload_absence" not in capture.meta["waits"]  # No absence was ever checked.
    assert gate_result(capture)["decision"]["exit_code"] == 2


def test_an_unreadable_client_version_is_exit_2_before_any_measurement():
    def wrap(runner):
        def run(argv, *, timeout):
            if argv == ("ollama", "--version"):
                text = "Warning: could not connect to a running Ollama instance\n"
                return subprocess.CompletedProcess(argv, 0, text, "")
            return runner(argv, timeout=timeout)

        return run

    capture = dry_capture(fake_contract(), wrap_runner=wrap)
    assert "client_version_unreadable" in capture.infra and "client_version_changed" not in capture.infra
    assert capture.requests == [] and capture.evidence is None
    assert capture.meta["client_version_raw"].startswith("Warning")
    assert gate_result(capture)["decision"]["exit_code"] == 2


@pytest.mark.parametrize("damage", ["incomplete", "corrupt"])
def test_l8_decode_result_and_baseline_ignore_failed_prefill(dry, tmp_path, monkeypatch, damage):
    from ledger import perf_prefill

    def failed(env):
        return {
            "fake": True,
            "decode_contract_sha256": env.contract.sha256,
            "report": {"status": "INCOMPLETE", "issues": ["SYNTHETIC failed warmup"]},
        }

    monkeypatch.setattr(perf_prefill, "run_prefill", failed)
    common = ["--contract", str(dry.contract), "--manifest", str(dry.l8_manifest), "--dry-run"]
    assert (
        main_l8(["run", "--session", "1", "--out-root", str(tmp_path), *common], script=SCRIPTS / "l8.py")
        == 0
    )
    documents = [json.loads(p.read_text()) for p in tmp_path.glob("L8-session*/run-*.json")]
    assert len(documents) == 2 and all(d["summary"]["valid"] for d in documents)
    # Make existing prefill coverage invalid without editing any decode run or hash-listed L8 file.
    path = next(dry.runs.glob("L8-session1-*/prefill.json"))
    original = path.read_bytes()
    try:
        path.write_text(
            "invalid JSON"
            if damage == "corrupt"
            else json.dumps(failed(type("Env", (), {"contract": fake_contract()})()))
        )
        out = tmp_path / "binding.json"
        assert (
            main_l8(
                ["aggregate", "--l8-dir", str(dry.runs), "--out", str(out), *common], script=SCRIPTS / "l8.py"
            )
            == 0
        )
        before, after = json.loads(dry.binding.read_text()), json.loads(out.read_text())
        assert after["report"]["prefill_coverage"][0]["status"] == "INCOMPLETE"
        assert before["bound_contract_snapshot"] == after["bound_contract_snapshot"]
        assert before["baseline_provenance"] == after["baseline_provenance"]
    finally:
        path.write_bytes(original)
