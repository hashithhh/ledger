"""Run 8B Gate 4 runners, owner-run in PowerShell (Run 8C). The scripts in scripts/perf/ call these mains.

Separate runners: L8, L9 gross, L9 unbound sensitivity, L10 (plus setup.py for
contracts/manifests). Each prints its own SHA-256, the manifest SHA-256, the
contract SHA-256 and the registration commit, then refuses to start (exit 2) if
anything differs from the manifest. B is never an argument. `--dry-run` uses the
deterministic fake (perf_fake): no GPU, no Ollama, outputs labelled FAKE.

Process exit codes: a run subcommand returns the worst decision exit code of its
runs (0 < 1 < 2; an L8 run is 0 valid / 2 invalid because no B exists yet). An
aggregate returns 0 for PASS, 1 for KILL and 2 for AMBER/INCOMPLETE/NOT_ESTABLISHED.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from ledger.perf_collector import JsonlJournal, OllamaCollector
from ledger.perf_contract import MemoryInterval, PerfContract, Residency
from ledger.perf_evidence import document_sha256
from ledger.perf_experiments import (
    L9_PAIR_ORDER,
    calibration_attempt,
    detection_round,
    dose_calibration,
    gross_verdict,
    l8_aggregate,
    l8_binding,
    l8_run_summary,
    l10_aggregate,
    loaded_window,
    sensitivity_verdict,
)
from ledger.perf_fake import FAKE_ARTIFACT_URI, FAKE_LABEL, ZONE, Scenario, VirtualEnv, fake_contract, is_fake
from ledger.perf_labels import RehearsalNotEvidence
from ledger.perf_loop import (
    HOST_SMOKE_LABEL,
    SMOKE_LABEL,
    GpuLineParser,
    LoopReader,
    PeriodicSampler,
    Telemetry,
    host_loop_argv,
    nvidia_loop_argv,
    parse_host_line,
    run_gpu_smoke,
    run_host_smoke,
)
from ledger.perf_manifest import (
    CANDIDATES_FORMAT,
    EXPERIMENTS,
    L8_RUNS_FORMAT,
    build_manifest,
    file_sha256,
    load_contract,
    load_json,
    verify_baseline,
    verify_candidates,
    verify_manifest,
)
from ledger.perf_preflight import (
    APP_CHECKLIST,
    client_config_sha256,
    closed_process_config,
    confirm_checklist,
    fake_checklist,
    session_ollama_check,
    session_preflight,
)
from ledger.perf_protocol import STARTUP_S, RunEnvironment, gate_result, run_once
from ledger.perf_telemetry import run_command

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = ROOT / "scratchpad"
OWNER_LABEL = "OWNER RUN - raw evidence for review; not a measurement claim until reviewed"
BINDING_FORMAT = "ledger-perf-l8-binding/v1"
DRY_START = datetime(2026, 11, 2, 9, 0, tzinfo=ZONE)
DRY_REBOOT_DAY = {1: 0, 2: 0, 3: 2, 4: 2, 5: 2}  # Dry-run sessions 1 and 3 follow a reboot.
# Dry-run scenarios (CORRECTNESS ONLY), chosen to reach every exit code through each runner.
SCENARIOS = {
    "pass": Scenario(),
    "regress": Scenario(rate_factor=0.9),
    "residency": Scenario(split_change_at=5),
    "memory": Scenario(memory_excursion_at=5),
    "ac_offline": Scenario(ac_offline_at=5),
    "gpu_stall": Scenario(gpu_stall_at=5),
    "timeout": Scenario(timeout_at=5),
    "low_ram": Scenario(free_ram_gib=2.5),
    "hot_start": Scenario(idle_temperature_c=45),
    "preload_vram": Scenario(idle_memory_mib=1000),
    "wrong_scheme": Scenario(power_scheme_guid="00000000-0000-0000-0000-000000000000"),
    "no_unload": Scenario(keep_loaded=True),
    "dose_no_effect": Scenario(injected_factor=1.0),
}


class Refuse(Exception):
    """Refusal before any measurement: exit 2 with the message."""


def _say(text: str) -> None:
    print(text, flush=True)


def _write(path: Path, document: dict) -> str:
    text = json.dumps(document, indent=1, allow_nan=False, ensure_ascii=True) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _label(fake: bool) -> str:
    return FAKE_LABEL if fake else OWNER_LABEL


def _out_dir(args, name: str, *, create=True) -> Path:
    root = Path(args.out_root).resolve()
    if not args.dry_run and not root.is_relative_to(SCRATCH.resolve()):
        raise Refuse(f"real runs write only under {SCRATCH} (gitignored), not {root}")
    path = root / f"{name}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}"
    if create:
        path.mkdir(parents=True, exist_ok=False)
    return path


def _common(parser: argparse.ArgumentParser, *, bound: bool) -> None:
    parser.add_argument("--manifest", required=True, type=Path)
    if bound:
        parser.add_argument(
            "--binding", required=True, type=Path, help="l8-binding.json from `l8.py aggregate`"
        )
        parser.add_argument("--l8-dir", required=True, type=Path, help="directory holding the L8 run files")
    else:
        parser.add_argument("--contract", required=True, type=Path)
    parser.add_argument("--out-root", type=Path, default=SCRATCH / "perf-runs")
    parser.add_argument("--ollama-exe", default=r"C:\Users\hashi\AppData\Local\Programs\Ollama\ollama.exe")
    parser.add_argument(
        "--dry-run", action="store_true", help="fake server and virtual time; outputs are FAKE"
    )
    parser.add_argument("--dry-run-scenario", choices=sorted(SCENARIOS), default="pass")


class Context:
    """Verified inputs for one runner invocation; any mismatch raises Refuse before measuring."""

    def __init__(self, args, *, experiment: str, script: Path, candidates_kind: str | None = None):
        self.args, self.experiment, self.fake = args, experiment, bool(args.dry_run)
        self.script_sha256 = file_sha256(script)
        self.binding = self.provenance = self.candidates_doc = None
        self.candidates: list[dict] = []
        if hasattr(args, "binding"):
            self.binding = load_json(args.binding)
            if self.binding.get("format") != BINDING_FORMAT or "bound_contract_snapshot" not in self.binding:
                raise Refuse("binding file is not an L8 PASS binding")
            self.contract = PerfContract.from_snapshot(self.binding["bound_contract_snapshot"])
            self.provenance = self.binding["baseline_provenance"]
        else:
            self.contract = load_contract(args.contract)
        if is_fake(self.contract) != self.fake:
            raise Refuse("--dry-run requires the FAKE contract, and real runs refuse it")
        if candidates_kind is not None:
            self.candidates_doc = load_json(args.candidates)
            self.candidates, problems = verify_candidates(
                self.candidates_doc, self.contract, kind=candidates_kind
            )
            if problems:
                raise Refuse("candidate manifest refused: " + "; ".join(problems))
        self.manifest = load_json(args.manifest)
        self.manifest_sha256 = file_sha256(args.manifest)
        _say(f"{'FAKE DRY RUN - ' if self.fake else ''}{experiment} runner")
        _say(f"runner script sha256: {self.script_sha256}")
        _say(f"manifest sha256:      {self.manifest_sha256}")
        _say(f"contract sha256:      {self.contract.sha256}")
        _say(f"registration commit:  {self.contract.registration_commit}")
        problems = verify_manifest(
            ROOT,
            self.manifest,
            self.contract,
            experiment=experiment,
            fake=self.fake,
            provenance=self.provenance,
            candidates=self.candidates_doc,
        )
        if self.binding is not None:
            problems += verify_baseline(self.contract, self.binding, args.l8_dir, fake=self.fake)
        if problems:
            raise Refuse("hash binding refused:\n  " + "\n  ".join(problems))
        if self.binding is not None:
            digest = document_sha256(self.provenance)
            _say(f"B from L8 provenance {digest}: {self.contract.baseline_decode_tps}")

    def runner_info(self) -> dict:
        return {"script_sha256": self.script_sha256, "manifest_sha256": self.manifest_sha256}


def production_environment(contract, checklist, journal, *, ollama_exe, utc):
    """The shared real telemetry/collector construction for gate runs and rehearsals."""
    rules = contract.guards
    collector = OllamaCollector(contract, journal=journal)
    residency = OllamaCollector(contract, journal=journal)
    gpu = LoopReader(
        "gpu",
        nvidia_loop_argv(rules),
        GpuLineParser(),
        max_gap_s=rules.max_gpu_gap_s,
        startup_s=STARTUP_S,
        journal=journal,
    )
    host = LoopReader(
        "host",
        host_loop_argv(ollama_exe),
        parse_host_line,
        max_gap_s=rules.max_host_gap_s,
        startup_s=STARTUP_S,
        journal=journal,
    )
    sampler = PeriodicSampler(
        "residency",
        residency.capture_residency,
        period_s=rules.host_period_s,
        max_gap_s=rules.max_host_gap_s,
        startup_s=STARTUP_S,
        journal=journal,
    )
    return RunEnvironment(
        contract,
        collector,
        Telemetry(gpu, host, sampler),
        checklist,
        run_command,
        time.perf_counter,
        time.sleep,
        utc,
        journal=journal,
    )


class Session:
    """One owner session (or one virtual dry-run session): checklist once, a fresh environment per run."""

    def __init__(self, ctx: Context, session: int, *, ask: Callable[[str], str] = input):
        self.ctx, self.session = ctx, session
        self.started_utc: str | None = None
        self.virtual: VirtualEnv | None = None
        self.build_preflight = None
        if ctx.fake:
            try:
                closed = closed_process_config()
            except ValueError as exc:
                raise Refuse(str(exc)) from exc
            start = DRY_START + timedelta(days=session - 1)
            boot = DRY_START + timedelta(days=DRY_REBOOT_DAY[session]) - timedelta(minutes=10)
            scenario = SCENARIOS[ctx.args.dry_run_scenario]
            origin = 1000.0 + 100_000.0 * session + (datetime.now(UTC).microsecond % 1000)
            self.virtual = VirtualEnv(ctx.contract, scenario, utc_start=start, boot_time=boot, origin=origin)
            try:
                self.build_preflight = {
                    "label": "FAKE SESSION PREFLIGHT - CORRECTNESS ONLY",
                    "closed_file_status": closed["status"],
                    "ollama_session": session_ollama_check(
                        ctx.contract, transport=httpx.MockTransport(self.virtual.handler)
                    ),
                }
            except ValueError as exc:
                raise Refuse(str(exc)) from exc
            self.checklist = fake_checklist(ctx.contract, rebooted=session in (1, 3))
            self.boot_time: str | None = boot.isoformat()
        else:
            if ctx.experiment == "L8":
                plan = [{"attempts": 3, "prefill": False}] * 2 + [{"attempts": 0, "prefill": True}]
            elif ctx.experiment == "L10":
                plan = [{"attempts": 3, "prefill": False}] * 4
            elif ctx.args.cmd == "calibrate":
                plan = [{"attempts": 1, "prefill": False}] * 2
            else:
                plan = [{"attempts": 3, "prefill": False}] * (2 + len(ctx.candidates))
            try:
                self.build_preflight = session_preflight(
                    ctx.contract, ctx.args.out_root, plan, runner=run_command, require_reviewed=True
                )
                self.build_preflight["ollama_session"] = session_ollama_check(ctx.contract)
            except ValueError as exc:
                raise Refuse(str(exc)) from exc
            _say(
                "BUILD PREFLIGHT: closed apps absent; disk requires "
                f"{self.build_preflight['disk_required_bytes']} bytes; "
                f"free {self.build_preflight['disk_free_bytes']} bytes"
            )
            _say(f"Owner pre-run checklist (pre-registration §4), {len(APP_CHECKLIST)} items:")
            self.checklist = confirm_checklist(ask, ask_reboot=True)
            if not self.checklist.confirmed:
                raise Refuse("checklist_unconfirmed: complete the owner checklist before starting a session")
            self.boot_time = None
        _say(f"deny-list status: {self.build_preflight['closed_file_status']}")

    def utc(self) -> str:
        return self.virtual.utc() if self.virtual else datetime.now(UTC).astimezone().isoformat()

    def environment(self, contract: PerfContract, journal: JsonlJournal) -> RunEnvironment:
        if self.virtual is not None:
            return self.virtual.environment(contract, self.checklist, journal)
        return production_environment(
            contract, self.checklist, journal, ollama_exe=self.ctx.args.ollama_exe, utc=self.utc
        )

    def run(self, out: Path, name: str, contract: PerfContract, *, attempts: int = 3, **labels) -> dict:
        if self.started_utc is None:
            self.started_utc = self.utc()
        journal_path = out / f"{name}.journal.jsonl"
        capture = run_once(self.environment(contract, JsonlJournal(journal_path)), attempts=attempts)
        result = gate_result(capture)
        parsed = (capture.meta.get("conditions") or {}).get("parsed") or {}
        if not self.ctx.fake and self.boot_time is None:
            self.boot_time = parsed.get("boot_time")
        journal_sha = file_sha256(journal_path) if journal_path.exists() else None
        evidence = capture.evidence_document
        document = {
            "label": _label(self.ctx.fake),
            "fake": self.ctx.fake,
            "experiment": self.ctx.experiment,
            "session": self.session,
            **labels,
            "runner": self.ctx.runner_info(),
            "build_preflight": self.build_preflight,
            "contract_sha256": contract.sha256,
            "registration_commit": contract.registration_commit,
            "infra": capture.infra,
            "preflight": capture.preflight,
            "meta": capture.meta,
            "telemetry": capture.telemetry,
            "requests": capture.requests,
            "decision": result["decision"],
            "core_decision": result["core_decision"],
            "analysis": result["analysis"],
            "evidence_sha256": result["evidence_sha256"],
            "evidence": evidence,
            "loaded": loaded_window(evidence) if evidence else None,
            "journal": {"file": journal_path.name, "sha256": journal_sha},
        }
        record = {
            "contract_snapshot": capture.contract_snapshot,
            "evidence": evidence,
            "source": "correctness" if self.ctx.fake else "owner",
            "propose": False,
            "request_records": [],
        }
        # Promotion path (owner ruling): L8 records are measurement-only (propose=false, no case).
        # Every full gate run under the frozen bound contract also carries a proposal form; the owner
        # imports exactly one, the first such run, INSTEAD of its plain record (same evidence hash).
        frozen_run = self.ctx.provenance is not None and contract.sha256 == self.ctx.contract.sha256
        proposal = record | {"propose": True, "baseline_provenance": self.ctx.provenance}
        if self.ctx.fake:  # FAKE pins plus an API-unstorable artifact URI: never importable.
            artifact = {"uri": FAKE_ARTIFACT_URI, "sha256": journal_sha or "0" * 64}
            document["fake_record_not_importable"] = record | {"artifacts": [artifact]}
            if frozen_run and attempts == 3:
                document["fake_proposal_not_importable"] = proposal | {"artifacts": [artifact]}
        elif evidence is not None and journal_sha:
            artifact = {"uri": journal_path.resolve().as_uri(), "sha256": journal_sha}
            document["record"] = record | {"artifacts": [artifact]}
            if frozen_run and attempts == 3:
                document["proposal_record"] = proposal | {"artifacts": [artifact]}
        for failure in capture.preflight:
            _say(f"PREFLIGHT FAILED (exit 2) [{failure['code']}]: {failure['message']}")
        decision = result["decision"]
        _say(f"{name}: exit {decision['exit_code']} {decision['reasons']} rates={decision['attempt_rates']}")
        return document

    def close(self, out: Path) -> None:
        _write(
            out / "session.json",
            {
                "label": _label(self.ctx.fake),
                "fake": self.ctx.fake,
                "experiment": self.ctx.experiment,
                "session": self.session,
                "build_preflight": self.build_preflight,
                "started_utc": self.started_utc,
                "ended_utc": self.utc(),
                "boot_time": self.boot_time,
                "rebooted": self.checklist.rebooted,
            },
        )


def _worst(codes: list[int]) -> int:
    return 2 if 2 in codes or not codes else 1 if 1 in codes else 0


def _verdict_code(verdict: str) -> int:
    return {"PASS": 0, "KILL": 1}.get(verdict, 2)


def _files(directory: Path, pattern: str) -> list[tuple[str, dict]]:
    return [
        (p.relative_to(directory).as_posix(), load_json(p)) for p in sorted(Path(directory).glob(pattern))
    ]


def _guarded(body: Callable[[], int]) -> int:
    try:
        return body()
    except (Refuse, RehearsalNotEvidence) as exc:
        _say(f"REFUSED (exit 2): {exc}")
        return 2


def _foreign(documents, ctx: Context) -> bool:
    return any(
        d.get("fake") is not ctx.fake or d.get("contract_sha256") != ctx.contract.sha256 for d in documents
    )


# L8 -------------------------------------------------------------------------
def main_l8(argv: list[str] | None = None, *, script: Path, ask: Callable[[str], str] = input) -> int:
    parser = argparse.ArgumentParser(prog="l8.py", description="L8 noise and baseline runs (owner-run)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="one L8 session: two independent runs")
    run.add_argument("--session", type=int, required=True, choices=range(1, 6))
    _common(run, bound=False)
    agg = sub.add_parser("aggregate", help="ten runs -> verdict; on PASS, B and its provenance")
    agg.add_argument("--l8-dir", required=True, type=Path)
    agg.add_argument("--out", required=True, type=Path)
    _common(agg, bound=False)
    args = parser.parse_args(argv)

    def body() -> int:
        ctx = Context(args, experiment="L8", script=script)
        if ctx.contract.baseline_decode_tps is not None or ctx.contract.binding_reference is not None:
            raise Refuse("L8 runs the unbound L8 contract; B is established by L8, never supplied to it")
        if args.cmd == "run":
            out = _out_dir(args, f"L8-session{args.session}", create=False)
            session = Session(ctx, args.session, ask=ask)
            out.mkdir(parents=True, exist_ok=False)
            codes = []
            for n in (1, 2):
                document = session.run(out, f"run-{n}", ctx.contract, run=n)
                document["summary"] = l8_run_summary(document)
                _write(out / f"run-{n}.json", document)
                codes.append(0 if document["summary"]["valid"] else 2)
            from ledger.perf_prefill import run_prefill

            try:
                prefill = run_prefill(
                    session.environment(ctx.contract, JsonlJournal(out / "prefill.journal.jsonl"))
                )
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                prefill = {"fake": ctx.fake, "report": {"status": "INCOMPLETE", "issues": [str(exc)]}}
            prefill["build_preflight"] = session.build_preflight
            _write(out / "prefill.json", prefill)
            _say(f"Report-only prefill: {prefill['report']['status']} (does not change decode exit)")
            session.close(out)
            _say(f"L8 session {args.session} written to {out}")
            return _worst(codes)
        runs = _files(args.l8_dir, "L8-session*/run-*.json")
        sessions = [doc for _, doc in _files(args.l8_dir, "L8-session*/session.json")]
        problems = []
        if _foreign([doc for _, doc in runs], ctx):
            problems.append("L8 files mix fake/real outputs or another contract")
        if len({(doc["session"], doc["run"]) for _, doc in runs}) != len(runs):
            problems.append(
                "duplicate session/run outputs: the owner must decide; nothing is selected silently"
            )
        summaries = [doc["summary"] for _, doc in runs]
        report = l8_aggregate(summaries, sessions)
        from ledger.perf_prefill import prefill_coverage, prefill_files

        report["prefill_coverage"] = prefill_coverage(
            prefill_files(args.l8_dir),
            ctx.contract.sha256,
            fake=ctx.fake,
        )
        if problems:
            report["problems"] = problems + report["problems"]
            report["verdict"] = "INCOMPLETE"
        manifest = {
            "format": L8_RUNS_FORMAT,
            "files": {name: file_sha256(args.l8_dir / name) for name, _ in runs},
        }
        binding = {
            "format": BINDING_FORMAT,
            "fake": ctx.fake,
            "label": _label(ctx.fake),
            "report": report,
            "l8_run_manifest": manifest,
        }
        if report["verdict"] == "PASS":
            binding |= l8_binding(ctx.contract, summaries, report, manifest)
        _write(args.out, binding)
        _say(f"L8 verdict: {report['verdict']} {report['problems']}")
        if report["verdict"] == "PASS":
            contract = binding["bound_contract_snapshot"]["contract"]
            _say(f"B = {contract['baseline_decode_tps']} (core median of the 30 L8 attempt rates)")
        return _verdict_code(report["verdict"])

    return _guarded(body)


# L10 ------------------------------------------------------------------------
def main_l10(argv: list[str] | None = None, *, script: Path, ask: Callable[[str], str] = input) -> int:
    parser = argparse.ArgumentParser(prog="l10.py", description="L10 false-block runs (owner-run)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="one L10 session: four scheduled runs against the frozen B")
    run.add_argument("--session", type=int, required=True, choices=range(1, 6))
    _common(run, bound=True)
    agg = sub.add_parser("aggregate", help="twenty slots -> verdict")
    agg.add_argument("--l10-dir", required=True, type=Path)
    agg.add_argument("--out", required=True, type=Path)
    _common(agg, bound=True)
    args = parser.parse_args(argv)

    def body() -> int:
        ctx = Context(args, experiment="L10", script=script)
        if args.cmd == "run":
            out = _out_dir(args, f"L10-session{args.session}", create=False)
            session = Session(ctx, args.session, ask=ask)
            out.mkdir(parents=True, exist_ok=False)
            codes = []
            for slot in range(1, 5):
                document = session.run(out, f"slot-{slot}", ctx.contract, slot=slot)
                _write(out / f"slot-{slot}.json", document)
                codes.append(document["decision"]["exit_code"])
            session.close(out)
            return _worst(codes)
        slots = [doc for _, doc in _files(args.l10_dir, "L10-session*/slot-*.json")]
        sessions = [doc for _, doc in _files(args.l10_dir, "L10-session*/session.json")]
        if _foreign(slots, ctx):
            raise Refuse("L10 files mix fake/real outputs or another contract")
        report = l10_aggregate(slots, ctx.contract.baseline_decode_tps, sessions)
        _write(args.out, {"label": _label(ctx.fake), "fake": ctx.fake, "report": report})
        _say(
            f"L10 verdict: {report['verdict']}; "
            f"false blocks {report['false_blocks']}/{report['valid_runs']}, "
            f"exit 2: {report['exit_2']}; {report['problems']}"
        )
        return _verdict_code(report["verdict"])

    return _guarded(body)


# L9 -------------------------------------------------------------------------
def _slug(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in name)


def _l9_main(argv, *, script: Path, kind: str, ask: Callable[[str], str]) -> int:
    experiment = "L9-gross" if kind == "gross" else "L9-sensitivity"
    parser = argparse.ArgumentParser(prog=f"l9_{kind}.py", description=f"{experiment} (owner-run)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cal = sub.add_parser("calibrate", help="one calibration pair (fixed order BC, CB, BC, CB, BC)")
    cal.add_argument("--dose", required=True)
    cal.add_argument("--pair", type=int, required=True, choices=range(1, 6))
    det = sub.add_parser("detect", help="one detection round: control, each dose once, control")
    det.add_argument("--round", type=int, required=True, choices=range(1, 6))
    agg = sub.add_parser("aggregate", help="calibrations and rounds -> per-dose verdicts")
    agg.add_argument("--l9-dir", required=True, type=Path)
    agg.add_argument("--out", required=True, type=Path)
    for command in (cal, det, agg):
        command.add_argument(
            "--candidates", required=True, type=Path, help="owner-approved candidate manifest"
        )
        _common(command, bound=True)
    args = parser.parse_args(argv)

    def body() -> int:
        ctx = Context(args, experiment=experiment, script=script, candidates_kind=kind)
        if not ctx.candidates:
            if kind == "sensitivity":
                _say("INCOMPLETE: no L9 sensitivity candidate is bound (pre-registration §6, L9-v2).")
                return 2
            raise Refuse("no gross candidate in the candidate manifest")
        doses = {c["name"]: c for c in ctx.candidates}
        if args.cmd == "calibrate":
            if args.dose not in doses:
                raise Refuse(f"unknown dose {args.dose!r}; the manifest has {sorted(doses)}")
            order = L9_PAIR_ORDER[args.pair - 1]
            out = _out_dir(args, f"{experiment}-calibration-{_slug(args.dose)}-pair{args.pair}", create=False)
            session = Session(ctx, 1, ask=ask)
            out.mkdir(parents=True, exist_ok=False)
            attempts, codes = {}, []
            for role in order:  # B: unchanged control attempt; C: injected attempt.
                contract = ctx.contract if role == "B" else doses[args.dose]["contract"]
                document = session.run(
                    out, f"attempt-{role}", contract, attempts=1, role=role, dose=args.dose
                )
                document["calibration"] = calibration_attempt(document, contract)
                _write(out / f"attempt-{role}.json", document)
                attempts[role] = document["calibration"]
                codes.append(0 if document["calibration"]["valid"] else 2)
            pair = {
                "dose": args.dose,
                "pair": args.pair,
                "order": order,
                "unchanged": attempts["B"],
                "injected": attempts["C"],
                "fake": ctx.fake,
                "contract_sha256": ctx.contract.sha256,
                "build_preflight": session.build_preflight,
            }
            _write(out / "pair.json", pair)
            _say(f"pair {args.pair} {order}: B={attempts['B']['rate']} C={attempts['C']['rate']}")
            return _worst(codes)
        if args.cmd == "detect":
            out = _out_dir(args, f"{experiment}-round{args.round}", create=False)
            session = Session(ctx, 1, ask=ask)
            out.mkdir(parents=True, exist_ok=False)
            before = session.run(out, "control-before", ctx.contract, role="control", round=args.round)
            _write(out / "control-before.json", before)
            slots = {}
            for dose in sorted(ctx.candidates, key=lambda c: c["severity_order"]):
                name = f"dose-{_slug(dose['name'])}"
                document = session.run(
                    out, name, dose["contract"], role="dose", dose=dose["name"], round=args.round
                )
                _write(out / f"{name}.json", document)
                slots[dose["name"]] = document["decision"]
            after = session.run(out, "control-after", ctx.contract, role="control", round=args.round)
            _write(out / "control-after.json", after)
            outcome = detection_round(
                ctx.contract.baseline_decode_tps, before["decision"], slots, after["decision"]
            )
            _write(
                out / "round.json",
                {
                    "round": args.round,
                    "fake": ctx.fake,
                    "contract_sha256": ctx.contract.sha256,
                    "build_preflight": session.build_preflight,
                    **outcome,
                },
            )
            _say(f"round {args.round}: {outcome['slots']} (control drift {outcome['control_drift_pct']})")
            codes = [before["decision"]["exit_code"], after["decision"]["exit_code"]]
            return _worst(codes + [d["exit_code"] for d in slots.values()])
        pair_docs = [doc for _, doc in _files(args.l9_dir, f"{experiment}-calibration-*/pair.json")]
        rounds = [doc for _, doc in _files(args.l9_dir, f"{experiment}-round*/round.json")]
        if _foreign(pair_docs + rounds, ctx):
            raise Refuse(f"{experiment} files mix fake/real outputs or another contract")
        pairs = defaultdict(list)
        for pair in pair_docs:
            pairs[pair["dose"]].append(pair)
        if len({r["round"] for r in rounds}) != len(rounds) or any(
            len({p["pair"] for p in group}) != len(group) for group in pairs.values()
        ):
            raise Refuse("duplicate rounds or pairs: the owner must decide; nothing is selected silently")
        rounds.sort(key=lambda r: r["round"])
        calibrations = {
            name: dose_calibration(sorted(pairs[name], key=lambda p: p["pair"])) for name in doses
        }
        if kind == "gross":
            rows = [gross_verdict(name, calibrations[name], rounds) for name in doses]
            verdicts = {row["verdict"] for row in rows}
            if "KILL" in verdicts:
                overall = "KILL"
            elif "INCOMPLETE" in verdicts:
                overall = "INCOMPLETE"
            elif verdicts == {"PASS"}:
                overall = "PASS"
            else:
                overall = "NOT_ESTABLISHED"
            report = {
                "experiment": experiment,
                "rows": rows,
                "calibrations": calibrations,
                "verdict": overall,
            }
        else:
            entries = [
                {"name": n, "severity_order": doses[n]["severity_order"], "calibration": calibrations[n]}
                for n in doses
            ]
            report = {
                "experiment": experiment,
                "calibrations": calibrations,
                **sensitivity_verdict(entries, rounds),
            }
        _write(args.out, {"label": _label(ctx.fake), "fake": ctx.fake, "report": report})
        _say(f"{experiment} verdict: {report['verdict']}")
        return _verdict_code(report["verdict"])

    return _guarded(body)


def main_l9_gross(argv: list[str] | None = None, *, script: Path, ask: Callable[[str], str] = input) -> int:
    return _l9_main(argv, script=script, kind="gross", ask=ask)


def main_l9_sensitivity(
    argv: list[str] | None = None, *, script: Path, ask: Callable[[str], str] = input
) -> int:
    """Its own runner: only `kind: sensitivity` candidates; INCOMPLETE (exit 2) while none is bound."""
    return _l9_main(argv, script=script, kind="sensitivity", ask=ask)


# Setup ----------------------------------------------------------------------
PIN_FIELDS = (
    "model_export_sha256",
    "power_settings_sha256",
    "performance_mode",
    "process_allowlist",
    "cuda_guard_reference",
)


def l8_contract(pins: dict) -> PerfContract:
    """Registered defaults plus owner pins only; B, residency, interval and binding stay unbound."""
    if not isinstance(pins, dict) or set(pins) != set(PIN_FIELDS):
        raise Refuse(f"pins file needs exactly {list(PIN_FIELDS)}")
    changes = {k: tuple(v) if k == "process_allowlist" else v for k, v in pins.items()}
    try:
        base = replace(PerfContract(), **changes)
    except (TypeError, ValueError) as exc:
        raise Refuse(f"pins rejected by the contract: {exc}") from exc
    return replace(base, client_config_sha256=client_config_sha256(base))


def fake_candidates(bound: PerfContract, *, kind: str = "gross", doses=((24, 1),)) -> dict:
    """Dry-run only: FAKE candidates matching the fake server's injected arm (num_gpu != -1)."""
    entries = []
    for num_gpu, order in doses:
        dose = replace(
            bound,
            num_gpu=num_gpu,
            expected_residency=Residency("ollama-ps-text/v1:37%/63% CPU/GPU", "ollama-ps-text/v1:3.9 GB"),
            loaded_memory_interval=MemoryInterval(3250, 3250),
        )
        dose = replace(dose, client_config_sha256=client_config_sha256(dose))
        entries.append(
            {
                "name": f"num_gpu={num_gpu}",
                "kind": kind,
                "severity_order": order,
                "contract_snapshot": dose.to_snapshot(),
            }
        )
    return {
        "format": CANDIDATES_FORMAT,
        "registration_commit": bound.registration_commit,
        "fake": True,
        "candidates": entries,
    }


def gpu_smoke(seconds: float, out_root: Path, *, popen: Callable | None = None, dry_run: bool = False) -> int:
    """Owner hardware check: the nvidia-smi loop reader alone, no Ollama, no inference, not scored."""
    root = Path(out_root).resolve()
    if not dry_run and not root.is_relative_to(SCRATCH.resolve()):
        raise Refuse(f"smoke output goes only under {SCRATCH} (gitignored), not {root}")
    out = root / f"gpu-smoke-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}"
    out.mkdir(parents=True, exist_ok=False)
    rules = PerfContract().guards  # Registered 250 ms period and 2 s maximum GPU gap.
    journal = JsonlJournal(out / "gpu-smoke.journal.jsonl")
    _say(SMOKE_LABEL)
    _say("command: " + " ".join(nvidia_loop_argv(rules)))
    kw = {"popen": popen} if popen is not None else {}
    report = run_gpu_smoke(seconds, rules, journal=journal, **kw)
    _write(
        out / "gpu-smoke.json",
        {
            "label": SMOKE_LABEL,
            "fake": True,
            "smoke": True,
            "argv": list(nvidia_loop_argv(rules)),
            "seconds": seconds,
            "report": report,
        },
    )
    _say(
        f"samples: {report['samples']}; max gap: {report['max_receipt_gap_s']} s "
        f"(registered maximum {report['registered_max_gap_s']} s); tail gap: {report['tail_gap_s']:.3f} s"
    )
    _say(f"stall/failure: {report['failure']}; verdict: {report['verdict']} (exit {report['exit_code']})")
    if report["verdict"] == "BUFFERED_DELIVERY":
        _say(
            "nvidia-smi produced rows on schedule (its own timestamps) but the pipe delivered them in bursts:"
            " the runners would latch false stalls and exit 2. Do not measure; report this."
        )
    _say(f"written to {out}")
    return report["exit_code"]


def host_smoke(seconds: float, out_root: Path, *, ollama_exe: str, popen: Callable | None = None) -> int:
    """Host sampler only, with output confined to scratchpad even when a test injects a process."""
    if not math.isfinite(seconds) or seconds <= 0:
        raise Refuse("host-smoke seconds must be finite and positive")
    root = Path(out_root).resolve()
    if not root.is_relative_to(SCRATCH.resolve()):
        raise Refuse(f"smoke output goes only under {SCRATCH} (gitignored), not {root}")
    out = root / f"host-smoke-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}"
    out.mkdir(parents=True, exist_ok=False)
    rules = PerfContract().guards
    journal = JsonlJournal(out / "host-smoke.journal.jsonl")
    _say(HOST_SMOKE_LABEL)
    _say("command: powershell.exe -NoProfile -NonInteractive -EncodedCommand <host sampler>")
    kw = {"popen": popen} if popen is not None else {}
    report = run_host_smoke(seconds, rules, ollama_exe=ollama_exe, journal=journal, **kw)
    _write(
        out / "host-smoke.json",
        {
            "label": HOST_SMOKE_LABEL,
            "fake": True,
            "smoke": True,
            "argv": list(host_loop_argv(ollama_exe)),
            "seconds": seconds,
            "report": report,
        },
    )
    _say(
        f"samples: {report['samples']}; max gap: {report['max_receipt_gap_s']} s "
        f"(registered maximum {report['registered_max_gap_s']} s); tail gap: {report['tail_gap_s']:.3f} s"
    )
    _say(f"stall/failure: {report['failure']}; verdict: {report['verdict']} (exit {report['exit_code']})")
    _say(f"unreadable samples: {report['unreadable_samples']}; written to {out}")
    return report["exit_code"]


def main_setup(
    argv: list[str] | None = None,
    *,
    script: Path,
    popen: Callable | None = None,
    runner: Callable | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="setup.py", description="contracts and manifests for the runners")
    sub = parser.add_subparsers(dest="cmd", required=True)
    contract = sub.add_parser("l8-contract", help="registered defaults + owner pins (no B)")
    contract.add_argument("--pins", type=Path)
    contract.add_argument("--dry-run", action="store_true", help="write the FAKE contract instead")
    contract.add_argument("--out", required=True, type=Path)
    manifest = sub.add_parser("manifest", help="hash every runner file and pin the contract")
    manifest.add_argument("--experiment", required=True, choices=EXPERIMENTS)
    manifest.add_argument("--contract", type=Path)
    manifest.add_argument("--binding", type=Path)
    manifest.add_argument("--candidates", type=Path)
    manifest.add_argument("--dry-run", action="store_true")
    manifest.add_argument("--out", required=True, type=Path)
    candidates = sub.add_parser("fake-candidates", help="dry-run only: FAKE L9 candidate manifest")
    candidates.add_argument("--binding", required=True, type=Path)
    candidates.add_argument("--kind", choices=("gross", "sensitivity"), default="gross")
    candidates.add_argument("--out", required=True, type=Path)
    smoke = sub.add_parser("gpu-smoke", help="hardware check: nvidia-smi loop reader alone, no inference")
    smoke.add_argument("--seconds", type=float, default=60.0)
    smoke.add_argument("--out-root", type=Path, default=SCRATCH / "perf-runs")
    host = sub.add_parser("host-smoke", help="hardware check: Windows host loop alone, no inference")
    host.add_argument("--seconds", type=float, default=60.0)
    host.add_argument("--out-root", type=Path, default=SCRATCH / "perf-runs")
    host.add_argument("--ollama-exe", default=r"C:\Users\hashi\AppData\Local\Programs\Ollama\ollama.exe")
    rehearsal = sub.add_parser("rehearse", help="full production path once; FAKE-labelled, never evidence")
    rehearsal.add_argument("--out-root", type=Path, default=SCRATCH / "rehearsals")
    rehearsal.add_argument("--ollama-exe", default=r"C:\Users\hashi\AppData\Local\Programs\Ollama\ollama.exe")
    rehearsal.add_argument("--short", action="store_true", help="four scored requests per attempt only")
    rehearsal.add_argument("--dry-run", action="store_true", help="synthetic transport and virtual time")
    from ledger.perf_owner_setup import add_setup_commands, build_candidates, capture_pins, observe_dose

    add_setup_commands(sub)
    args = parser.parse_args(argv)
    _say(f"setup script sha256: {file_sha256(script)}")

    def body() -> int:
        if args.cmd == "rehearse":
            from ledger.perf_rehearsal import rehearse

            return rehearse(args, script=script)
        if args.cmd in {"capture-pins", "observe-dose", "l9-candidates"}:
            try:
                if args.cmd == "capture-pins":
                    return capture_pins(args, runner=runner or run_command)
                if args.cmd == "observe-dose":
                    return observe_dose(
                        args,
                        runner=runner or run_command,
                        popen=popen,
                        scratch=SCRATCH,
                        fake=runner is not None or popen is not None,
                    )
                return build_candidates(args)
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                raise Refuse(str(exc)) from exc
        if args.cmd == "host-smoke":
            return host_smoke(args.seconds, args.out_root, ollama_exe=args.ollama_exe, popen=popen)
        if args.cmd == "gpu-smoke":
            return gpu_smoke(args.seconds, args.out_root, popen=popen, dry_run=popen is not None)
        if args.cmd == "l8-contract":
            if args.dry_run == (args.pins is not None):
                raise Refuse("give exactly one of --pins or --dry-run")
            built = fake_contract() if args.dry_run else l8_contract(load_json(args.pins))
            _write(args.out, built.to_snapshot())
            _say(f"contract sha256: {built.sha256}")
            return 0
        if args.cmd == "fake-candidates":
            bound = PerfContract.from_snapshot(load_json(args.binding)["bound_contract_snapshot"])
            if not is_fake(bound):
                raise Refuse("fake-candidates only accepts a FAKE binding")
            _write(args.out, fake_candidates(bound, kind=args.kind))
            return 0
        provenance = candidates_doc = None
        if args.binding is not None:
            binding = load_json(args.binding)
            built = PerfContract.from_snapshot(binding["bound_contract_snapshot"])
            provenance = binding["baseline_provenance"]
        elif args.contract is not None:
            built = load_contract(args.contract)
        else:
            raise Refuse("give --contract (L8) or --binding (L9/L10)")
        if args.candidates is not None:
            candidates_doc = load_json(args.candidates)
        if is_fake(built) != args.dry_run:
            raise Refuse("--dry-run manifests pin only the FAKE contract; real manifests only a real one")
        document = build_manifest(
            ROOT,
            built,
            experiment=args.experiment,
            fake=args.dry_run,
            provenance=provenance,
            candidates=candidates_doc,
        )
        _say(f"manifest sha256: {_write(args.out, document)}")
        return 0

    return _guarded(body)


def run_script(main: Callable[..., int], script: str) -> None:
    sys.exit(main(sys.argv[1:], script=Path(script)))
