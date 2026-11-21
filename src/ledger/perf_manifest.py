"""Run 8B Gate 4 hash binding: runner manifest, contract pin and B-from-L8 verification. No I/O on import.

A runner refuses to start unless every runner/library file, the contract hash,
model digest, Ollama version (and, after L8, the baseline provenance and L9
candidate manifest) equal the owner-written manifest. No runner accepts B as an
argument: L9/L10 load the bound contract and re-derive B from the hash-listed
L8 run files with the core's formula, so a hand-typed B cannot pass.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields, replace
from pathlib import Path

from ledger.perf_contract import PerfContract
from ledger.perf_evidence import baseline_provenance_issues, document_sha256
from ledger.perf_gate import baseline_rate
from ledger.perf_labels import refuse_rehearsal

FORMAT = "ledger-perf-runner-manifest/v1"
L8_RUNS_FORMAT = "ledger-perf-l8-runs/v1"
CANDIDATES_FORMAT = "ledger-perf-l9-candidates/v1"
EXPERIMENTS = ("L8", "L9-gross", "L9-sensitivity", "L10")
RUNNER_FILES = (
    "scripts/perf/l8.py",
    "scripts/perf/l9_gross.py",
    "scripts/perf/l9_sensitivity.py",
    "scripts/perf/l10.py",
    "scripts/perf/setup.py",
    "src/ledger/perf_runners.py",
    "src/ledger/perf_protocol.py",
    "src/ledger/perf_experiments.py",
    "src/ledger/perf_loop.py",
    "src/ledger/perf_preflight.py",
    "src/ledger/perf_manifest.py",
    "src/ledger/perf_fake.py",
    "src/ledger/perf_gate.py",
    "src/ledger/perf_contract.py",
    "src/ledger/perf_collector.py",
    "src/ledger/perf_telemetry.py",
    "src/ledger/perf_evidence.py",
    "src/ledger/perf_prefill.py",
    "src/ledger/perf_prefill_prompts.json",
    "src/ledger/perf_owner_setup.py",
    "src/ledger/perf_closed_processes.json",
    "src/ledger/perf_labels.py",
    "src/ledger/perf_rehearsal.py",
    "src/ledger/perf_host_linux.py",  # Amendment 5 section 9 item 1 (Linux host sampler).
    "src/ledger/perf_linux_setup.py",  # Amendment 5 4.1-4.9 preflights, pins, process snapshot.
    "src/ledger/perf_closed_processes_linux.json",  # Amendment 5 4.8 deny list (owner-built).
)
# Fields an L9 candidate may change relative to the frozen contract (§6 "narrowly scoped
# exceptions ... for its injection arm only"); B and its binding must stay identical.
CANDIDATE_FIELDS = frozenset(
    {
        "num_gpu",
        "expected_residency",
        "loaded_memory_interval",
        "model",
        "model_digest",
        "model_export_sha256",
        "client_config_sha256",
        "guards",
    }
)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def runner_hashes(root: Path) -> dict[str, str]:
    return {name: file_sha256(Path(root) / name) for name in RUNNER_FILES}


def load_json(path: Path) -> dict:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    refuse_rehearsal(document)
    return document


def load_contract(path: Path) -> PerfContract:
    return PerfContract.from_snapshot(load_json(path))  # Recomputes and checks the contract digest.


def build_manifest(
    root: Path,
    contract: PerfContract,
    *,
    experiment: str,
    fake: bool,
    provenance: dict | None = None,
    candidates: dict | None = None,
) -> dict:
    if experiment not in EXPERIMENTS:
        raise ValueError(f"unknown experiment {experiment!r}")
    return {
        "format": FORMAT,
        "experiment": experiment,
        "fake": fake,
        "registration_commit": contract.registration_commit,
        "contract_sha256": contract.sha256,
        "model_digest": contract.model_digest,
        "ollama_version": contract.ollama_version,
        "baseline_provenance_sha256": None if provenance is None else document_sha256(provenance),
        "candidates_sha256": None if candidates is None else document_sha256(candidates),
        "files": runner_hashes(root),
    }


def verify_manifest(
    root: Path,
    manifest: dict,
    contract: PerfContract,
    *,
    experiment: str,
    fake: bool,
    provenance: dict | None = None,
    candidates: dict | None = None,
) -> list[str]:
    """Every difference is a refusal reason; an empty list means the runner may start."""
    if not isinstance(manifest, dict):
        return ["manifest unreadable"]
    problems = []
    expected = build_manifest(
        root, contract, experiment=experiment, fake=fake, provenance=provenance, candidates=candidates
    )
    for key in expected:
        if key != "files" and manifest.get(key) != expected[key]:
            problems.append(f"manifest {key} differs (manifest {manifest.get(key)!r}, now {expected[key]!r})")
    recorded = manifest.get("files")
    if not isinstance(recorded, dict) or set(recorded) != set(RUNNER_FILES):
        problems.append("manifest file list differs from the runner file set")
    else:
        problems += [f"file hash differs: {n}" for n in RUNNER_FILES if recorded[n] != expected["files"][n]]
    if set(manifest) != set(expected):
        problems.append("manifest has unknown or missing keys")
    return problems


def verify_baseline(contract: PerfContract, binding: dict, l8_dir: Path, *, fake: bool) -> list[str]:
    """B, its provenance and the L8 run files must agree; B is recomputed, never read from a flag."""
    if contract.baseline_decode_tps is None:
        return ["contract has no B; run L8 and bind first"]
    provenance, run_manifest = binding.get("baseline_provenance"), binding.get("l8_run_manifest")
    problems = baseline_provenance_issues(provenance, contract)
    if problems:
        return problems
    if not isinstance(run_manifest, dict) or run_manifest.get("format") != L8_RUNS_FORMAT:
        return ["L8 run manifest missing or unreadable"]
    if document_sha256(run_manifest) != provenance["l8_manifest_sha256"]:
        problems.append("l8_manifest_sha256 does not match the L8 run manifest")
    runs = []
    for name, digest in sorted(run_manifest.get("files", {}).items()):
        path = Path(l8_dir) / name
        if not path.is_file() or file_sha256(path) != digest:
            problems.append(f"L8 run file missing or changed: {name}")
            continue
        document = load_json(path)
        if document.get("fake") is not fake:
            problems.append(f"L8 run file fake={document.get('fake')!r} cannot bind this contract: {name}")
        if document.get("summary", {}).get("valid") is not True:
            problems.append(f"L8 run file is not a valid L8 run: {name}")
        runs.append(
            {
                "session": document.get("session"),
                "evidence_sha256": document.get("evidence_sha256"),
                "attempt_rates": document.get("core_decision", {}).get("attempt_rates"),
            }
        )
    if problems:
        return problems

    def key(run):
        return (run["session"], run["evidence_sha256"])

    if sorted(runs, key=key) != sorted(provenance["runs"], key=key):
        problems.append("provenance runs differ from the hash-listed L8 run files")
    elif baseline_rate([r for run in runs for r in run["attempt_rates"]]) != contract.baseline_decode_tps:
        problems.append("B is not the registered median of the L8 run files' attempt rates")
    return problems


def verify_candidates(candidates: dict, frozen: PerfContract, *, kind: str) -> tuple[list[dict], list[str]]:
    """Owner-approved L9 candidate manifest; each candidate keeps the frozen B and binding."""
    if not isinstance(candidates, dict) or candidates.get("format") != CANDIDATES_FORMAT:
        return [], ["candidate manifest missing or unreadable"]
    problems, selected = [], []
    if candidates.get("registration_commit") != frozen.registration_commit:
        problems.append("candidate manifest registration_commit differs")
    for entry in candidates.get("candidates", []):
        if not isinstance(entry, dict) or entry.get("kind") != kind:
            continue
        name = entry.get("name")
        try:
            contract = PerfContract.from_snapshot(entry["contract_snapshot"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"candidate {name!r}: contract snapshot invalid")
            continue
        changed = {
            f.name for f in fields(PerfContract) if getattr(contract, f.name) != getattr(frozen, f.name)
        }
        if changed - CANDIDATE_FIELDS:
            problems.append(f"candidate {name!r} changes pinned fields {sorted(changed - CANDIDATE_FIELDS)}")
        if replace(contract.guards, memory_clock_mhz=frozen.guards.memory_clock_mhz) != frozen.guards:
            problems.append(f"candidate {name!r} changes guards other than memory_clock_mhz")
        if not contract.bound:
            problems.append(f"candidate {name!r} is not fully bound (per-dose residency/interval)")
        if not isinstance(entry.get("severity_order"), int) or not isinstance(name, str) or not name:
            problems.append(f"candidate {name!r} needs a name and an integer severity_order")
        selected.append({"name": name, "severity_order": entry.get("severity_order"), "contract": contract})
    names = [c["name"] for c in selected]
    if len(set(names)) != len(names):
        problems.append("candidate names repeat")
    return selected, problems
