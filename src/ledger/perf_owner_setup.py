"""Owner-invoked pin capture and gross-dose observations/building. No network or inference."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, replace
from pathlib import Path

from ledger.perf_collector import parse_ollama_ps, strict_json
from ledger.perf_contract import MemoryInterval, PerfContract, readable_text
from ledger.perf_evidence import document_sha256
from ledger.perf_loop import (
    HOST_LOOP_SCRIPT,
    GpuLineParser,
    LoopReader,
    host_loop_argv,
    nvidia_loop_argv,
    run_gpu_smoke,
)
from ledger.perf_manifest import (
    CANDIDATE_FIELDS,
    CANDIDATES_FORMAT,
    file_sha256,
    load_json,
    verify_baseline,
    verify_candidates,
)
from ledger.perf_preflight import client_config_sha256
from ledger.perf_telemetry import run_command

OBSERVATION_FORMAT = "ledger-perf-gross-observation/v1"
DOSES = (24, 16, 8)


def write_new(path, data):
    with Path(path).open("x", encoding="utf-8", newline="\n") as output:
        json.dump(data, output, indent=2, allow_nan=False)
        output.write("\n")


def settings_hash_argv():
    # Reuse the sampler's EXACT PowerShell-native text decoding and Hash-Text implementation.
    prefix = HOST_LOOP_SCRIPT.split("$InstanceRefreshSeconds =", 1)[0]
    script = (
        prefix
        + """
try {
    $settings = (& powercfg /qh SCHEME_CURRENT) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw 'power settings export failed' }
    Hash-Text $settings
} finally { $sha.Dispose() }
"""
    )
    import base64

    return (*host_loop_argv("")[:4], base64.b64encode(script.encode("utf-16-le")).decode("ascii"))


def capture_pins(args, *, runner=run_command):
    if args.out.exists():
        raise ValueError("refuse to overwrite pins output")
    show = strict_json(args.model_export_json.read_bytes())
    # The full /api/show object is required; no guessed subset or fabricated missing export fields.
    if (
        not all(key in show for key in ("modelfile", "parameters", "template", "details"))
        or not isinstance(show.get("details"), dict)
        or any(not isinstance(show.get(key), str) for key in ("modelfile", "parameters", "template"))
    ):
        raise ValueError("ambiguous/incomplete model export: provide the complete /api/show JSON")
    processes = json.loads(args.process_allowlist.read_text(encoding="utf-8"))
    if not isinstance(processes, list) or any(
        not readable_text(p) or p != p.lower() or not re.match(r"^[a-z]:\\", p) for p in processes
    ):
        raise ValueError("ambiguous process allowlist: declare exact lowercase Windows executable paths")
    if not readable_text(args.performance_mode) or not readable_text(args.cuda_guard_reference):
        raise ValueError(
            "performance mode and CUDA qualification must be explicit, nonblank owner declarations"
        )
    result = runner(settings_hash_argv(), timeout=30)
    digest = (result.stdout or "").strip()
    if result.returncode or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("power settings hash unreadable")
    pins = {
        "model_export_sha256": document_sha256(show),
        "power_settings_sha256": digest,
        "performance_mode": args.performance_mode,
        "process_allowlist": processes,
        "cuda_guard_reference": args.cuda_guard_reference,
    }
    for key, value in pins.items():
        print(f"{key}: {json.dumps(value)}", flush=True)
    write_new(args.out, pins)
    return 0


def bound_inputs(binding_path, l8_dir):
    binding = load_json(binding_path)
    if (
        not isinstance(binding, dict)
        or not isinstance(binding.get("report"), dict)
        or type(binding.get("fake")) is not bool
    ):
        raise ValueError("L8 binding shape or fake/real declaration unreadable")
    if (
        binding.get("format") != "ledger-perf-l8-binding/v1"
        or binding.get("report", {}).get("verdict") != "PASS"
    ):
        raise ValueError("L8 PASS binding required")
    contract = PerfContract.from_snapshot(binding["bound_contract_snapshot"])
    try:
        problems = verify_baseline(contract, binding, l8_dir, fake=binding.get("fake") is True)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        raise ValueError("L8 binding data unreadable") from exc
    if problems:
        raise ValueError("L8 binding refused: " + "; ".join(problems))
    return binding, contract


def observation_values(document, contract):
    if not isinstance(document, dict):
        raise ValueError("gross observation must be an object")
    if document.get("format") != OBSERVATION_FORMAT or document.get("num_gpu") not in DOSES:
        raise ValueError("unknown or unreadable gross observation")
    if document.get("contract_sha256") != contract.sha256:
        raise ValueError("observation contract hash mismatch")
    if type(document.get("fake")) is not bool:
        raise ValueError("observation must declare fake/real mode")
    clock = document.get("memory_clock_mhz")
    if type(clock) is not int or clock <= 0:
        raise ValueError("explicit memory-clock setting is required")
    samples = document.get("gpu", [])
    if (
        not isinstance(samples, list)
        or len(samples) < 2
        or any(
            not isinstance(s, dict) or type(s.get("memory_used_mib")) is not int or s["memory_used_mib"] < 0
            for s in samples
        )
    ):
        raise ValueError("GPU memory observations unreadable")
    report = document.get("gpu_report", {})
    if not isinstance(report, dict) or report.get("exit_code") != 0 or report.get("verdict") != "OK":
        raise ValueError("GPU observation coverage invalid")
    if (
        report.get("samples") != len(samples)
        or report.get("registered_max_gap_s") != contract.guards.max_gpu_gap_s
    ):
        raise ValueError("GPU observation coverage unreadable")
    for key in ("max_receipt_gap_s", "tail_gap_s"):
        value = report.get(key)
        if (
            type(value) not in (int, float)
            or not math.isfinite(value)
            or not 0 <= value <= contract.guards.max_gpu_gap_s
        ):
            raise ValueError("GPU observation gaps invalid")
    times = [s.get("timestamp") for s in samples]
    if any(type(t) not in (int, float) or not math.isfinite(t) for t in times) or any(
        not 0 < b - a <= contract.guards.max_gpu_gap_s for a, b in zip(times, times[1:], strict=False)
    ):
        raise ValueError("GPU observation timestamps invalid")
    raw = document.get("ollama_ps", [])
    if not isinstance(raw, list) or len(raw) != 2:
        raise ValueError("before/after ollama ps observations required")
    residency = [parse_ollama_ps(text, contract).residency for text in raw]
    if residency[0] != residency[1]:
        raise ValueError("observed residency changed")
    memory = [s["memory_used_mib"] for s in samples]
    return residency[0], min(memory), max(memory), clock


def observe_dose(args, *, runner=run_command, popen=None, scratch, fake=False):
    if args.out.exists():
        raise ValueError("refuse to overwrite observation")
    if not args.out.resolve().is_relative_to(Path(scratch).resolve()):
        raise ValueError("observations write only under scratchpad")
    if (
        not math.isfinite(args.seconds)
        or args.seconds <= 0
        or type(args.memory_clock_mhz) is not int
        or args.memory_clock_mhz <= 0
        or args.num_gpu not in DOSES
    ):
        raise ValueError("positive duration and explicit memory-clock setting required")
    binding, contract = bound_inputs(args.binding, args.l8_dir)
    if bool(binding.get("fake")) != fake:
        raise ValueError("fake/real observation mode mismatch")

    def ps():
        result = runner(("ollama", "ps"), timeout=contract.guards.max_host_gap_s)
        if result.returncode:
            raise ValueError("ollama ps failed")
        parse_ollama_ps(result.stdout, contract)
        return result.stdout

    before = ps()
    kw = {"popen": popen} if popen is not None else {}
    reader = LoopReader(
        "gpu",
        nvidia_loop_argv(contract.guards),
        GpuLineParser(),
        max_gap_s=contract.guards.max_gpu_gap_s,
        startup_s=15,
        **kw,
    )
    report = run_gpu_smoke(args.seconds, contract.guards, reader=reader)
    after = ps()
    document = {
        "format": OBSERVATION_FORMAT,
        "label": "OWNER OBSERVATION - NO INFERENCE - NOT GATE EVIDENCE"
        if not fake
        else "FAKE OBSERVATION - CORRECTNESS ONLY - NOT EVIDENCE",
        "fake": fake,
        "contract_sha256": contract.sha256,
        "num_gpu": args.num_gpu,
        "dose_declaration": "owner declares model already loaded at this num_gpu; not inferred from ps",
        "memory_clock_mhz": args.memory_clock_mhz,
        "seconds": args.seconds,
        "ollama_ps": [before, after],
        "gpu": [asdict(s) for s in reader.samples],
        "gpu_report": report,
        "gpu_lines": [asdict(line) for line in reader.lines],
    }
    # Retain invalid raw observations too, labelled; they cannot construct candidates.
    write_new(args.out, document)
    observation_values(document, contract)
    print(f"observation: {args.out}; sha256: {file_sha256(args.out)}", flush=True)
    return 0


def build_candidates(args):
    if args.out.exists():
        raise ValueError("refuse to overwrite candidate manifest")
    binding, frozen = bound_inputs(args.binding, args.l8_dir)
    if type(args.memory_margin_mib) is not int or args.memory_margin_mib < 0:
        raise ValueError("memory margin must be nonnegative")
    entries, references, seen = [], [], set()
    for path in args.observation:
        doc = load_json(path)
        residency, low, high, clock = observation_values(doc, frozen)
        if bool(doc.get("fake")) != bool(binding.get("fake")):
            raise ValueError("fake/real observations cannot mix")
        dose = doc["num_gpu"]
        if dose in seen:
            raise ValueError("duplicate dose observation")
        seen.add(dose)
        print(
            f"num_gpu={dose}: observed [{low}, {high}] MiB; spread {high - low} MiB; "
            f"margin {args.memory_margin_mib}"
        )
        if low < args.memory_margin_mib:
            raise ValueError("memory margin would make the interval negative; no clamping is allowed")
        candidate = replace(
            frozen,
            num_gpu=dose,
            expected_residency=residency,
            loaded_memory_interval=MemoryInterval(
                low - args.memory_margin_mib, high + args.memory_margin_mib
            ),
            guards=replace(frozen.guards, memory_clock_mhz=clock),
        )
        candidate = replace(candidate, client_config_sha256=client_config_sha256(candidate))
        entries.append(
            {
                "name": f"num_gpu={dose}",
                "kind": "gross",
                "severity_order": DOSES.index(dose) + 1,
                "contract_snapshot": candidate.to_snapshot(),
            }
        )
        references.append({"file": str(path), "sha256": file_sha256(path), "num_gpu": dose})
    if seen != set(DOSES):
        raise ValueError("exactly doses 24,16,8 must be observed; control -1 is not a candidate")
    document = {
        "format": CANDIDATES_FORMAT,
        "registration_commit": frozen.registration_commit,
        "fake": bool(binding.get("fake")),
        "candidates": sorted(entries, key=lambda e: e["severity_order"]),
        "observations": references,
        "memory_margin_mib": args.memory_margin_mib,
        "allowed_injection_fields": sorted(CANDIDATE_FIELDS),
        "binding_sha256": file_sha256(args.binding),
    }
    _, problems = verify_candidates(document, frozen, kind="gross")
    if problems:
        raise ValueError("candidate manifest refused: " + "; ".join(problems))
    write_new(args.out, document)
    print(f"candidates: {args.out}; sha256: {file_sha256(args.out)}", flush=True)
    return 0


def add_setup_commands(sub):
    pins = sub.add_parser(
        "capture-pins", help="offline /api/show export + owner declarations + local power hash"
    )
    pins.add_argument("--model-export-json", required=True, type=Path)
    pins.add_argument("--performance-mode", required=True)
    pins.add_argument(
        "--process-allowlist", required=True, type=Path, help="JSON array of exact lowercase paths"
    )
    pins.add_argument("--cuda-guard-reference", required=True)
    pins.add_argument("--out", required=True, type=Path)
    observe = sub.add_parser(
        "observe-dose", help="owner-loaded gross dose: ps text and GPU loop, no inference"
    )
    observe.add_argument("--num-gpu", type=int, required=True, choices=DOSES)
    observe.add_argument("--seconds", type=float, required=True)
    observe.add_argument(
        "--memory-clock-mhz", type=int, required=True, help="owner-declared configured setting"
    )
    candidates = sub.add_parser("l9-candidates", help="gross only: approved L8 binding + dose observations")
    candidates.add_argument("--kind", required=True, choices=("gross",))
    candidates.add_argument("--observation", action="append", required=True, type=Path)
    candidates.add_argument("--memory-margin-mib", type=int, required=True)
    for command in (observe, candidates):
        command.add_argument("--binding", required=True, type=Path)
        command.add_argument("--l8-dir", required=True, type=Path)
        command.add_argument("--out", required=True, type=Path)
