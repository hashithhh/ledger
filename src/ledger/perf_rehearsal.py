"""Owner-only rehearsal orchestration. The protocol and real environment are shared with gate runs."""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx

from ledger.perf_collector import JsonlJournal
from ledger.perf_contract import PerfContract
from ledger.perf_fake import Scenario, VirtualEnv, fake_contract
from ledger.perf_gate import ATTEMPTS, REQUESTS_PER_ATTEMPT
from ledger.perf_labels import REHEARSAL_LABEL, REHEARSAL_WORKLOAD
from ledger.perf_manifest import file_sha256, runner_hashes
from ledger.perf_preflight import (
    client_config_sha256,
    closed_process_config,
    confirm_checklist,
    fake_checklist,
    session_ollama_check,
    session_preflight,
)
from ledger.perf_protocol import gate_result, run_once

# Unregistered rehearsal build choice: only the scored count changes, never warm-up or telemetry.
SHORT_REQUESTS_PER_ATTEMPT = 4


class RehearsalJournal(JsonlJournal):
    def __init__(self, path, closed_file_status):
        super().__init__(path)
        self.closed_file_status = closed_file_status

    def write(self, record):
        super().write(
            record
            | {
                "label": REHEARSAL_LABEL,
                "rehearsal": True,
                "fake": True,
                "closed_file_status": self.closed_file_status,
            }
        )


def rehearse(args, *, script, ask=None):
    from ledger.perf_runners import DRY_START, ROOT, Refuse, _out_dir, _say, _write, production_environment

    # Reuse the real out-root guard even for virtual rehearsals, before invoking any provider.
    out = _out_dir(SimpleNamespace(out_root=args.out_root, dry_run=False), "rehearsal", create=False)
    labels = {"label": REHEARSAL_LABEL, "fake": True, "rehearsal": True, "short": args.short}
    _say(REHEARSAL_LABEL + (" - SHORT" if args.short else " - FULL"))
    wall_start = time.perf_counter()
    count = SHORT_REQUESTS_PER_ATTEMPT if args.short else REQUESTS_PER_ATTEMPT
    base = fake_contract() if args.dry_run else PerfContract()
    contract = replace(base, workload_id=REHEARSAL_WORKLOAD)
    contract = replace(contract, client_config_sha256=client_config_sha256(contract))
    virtual = None
    try:
        if args.dry_run:
            closed = closed_process_config()
            _say(f"deny-list status: {closed['status']}")
            virtual = VirtualEnv(
                contract, Scenario(), utc_start=DRY_START, boot_time=DRY_START - timedelta(minutes=10)
            )
            build_preflight = {
                "label": "FAKE SESSION PREFLIGHT - CORRECTNESS ONLY",
                "closed_file_status": closed["status"],
                "ollama_session": session_ollama_check(
                    contract, transport=httpx.MockTransport(virtual.handler)
                ),
            }
        else:
            from ledger.perf_telemetry import run_command

            build_preflight = session_preflight(
                contract,
                args.out_root,
                [{"attempts": ATTEMPTS, "prefill": False, "scored_requests_per_attempt": count}],
                runner=run_command,
                require_reviewed=False,
            )
            _say(f"deny-list status: {build_preflight['closed_file_status']}")
            build_preflight["ollama_session"] = session_ollama_check(contract)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Refuse(str(exc)) from exc
    status = build_preflight["closed_file_status"]
    checklist = (
        fake_checklist(contract, rebooted=None)
        if args.dry_run
        else confirm_checklist(ask or input, ask_reboot=False)
    )
    if not checklist.confirmed:
        raise Refuse("checklist_unconfirmed: complete the owner checklist before starting a rehearsal")
    # No output exists until path, deny-list, capacity, Ollama and checklist checks pass.
    out.mkdir(parents=True, exist_ok=False)
    manifest = {
        **labels,
        "format": "ledger-perf-rehearsal-manifest/v1",
        "binding_required": False,
        "script_sha256": file_sha256(script),
        "files": runner_hashes(ROOT),
        "contract_snapshot": contract.to_snapshot(),
        "scored_attempts": ATTEMPTS,
        "scored_requests_per_attempt": count,
        "synthetic_transport": args.dry_run,
        "closed_file_status": status,
    }
    manifest_path = out / "rehearsal-manifest.json"
    manifest_sha = _write(manifest_path, manifest)
    journal_path = out / "rehearsal.journal.jsonl"
    journal = RehearsalJournal(journal_path, status)
    journal.write({"kind": "rehearsal-start", "manifest_sha256": manifest_sha})
    capture, env = None, None
    failure = None
    try:
        if args.dry_run:
            env = virtual.environment(contract, checklist, journal)
        else:
            env = production_environment(
                contract,
                checklist,
                journal,
                ollama_exe=args.ollama_exe,
                utc=lambda: datetime.now(UTC).astimezone().isoformat(),
            )
        env.rehearsal = True
        # Only this explicitly labelled mode permits an absent export pin and reduced scored count.
        capture = run_once(env, scored_requests_per_attempt=count)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        failure = f"{type(exc).__name__}: {exc}"
    finally:
        if env is not None:
            env.collector.http.close()
            residency_owner = getattr(env.telemetry.residency.capture, "__self__", None)
            if residency_owner is not None:
                residency_owner.http.close()
    changed = runner_hashes(ROOT) != manifest["files"]
    completed = (
        capture is not None
        and not capture.infra
        and capture.meta.get("warmup", {}).get("stable") is True
        and sum(r["phase"] == "steady" and r["error"] is None for r in capture.requests) == ATTEMPTS * count
        and sum(
            r["phase"] in {"first_after_idle_60s", "wake", "after_wake"} and r["error"] is None
            for r in capture.requests
        )
        == 3
        and failure is None
        and not changed
    )
    verdict = "COMPLETED_NOT_EVIDENCE" if completed else "INCOMPLETE_NOT_EVIDENCE"
    result = gate_result(capture) if capture is not None else None
    wall_seconds = time.perf_counter() - wall_start
    journal.write({"kind": "rehearsal-end", "verdict": verdict, "total_wall_s": wall_seconds})
    journal_size = journal_path.stat().st_size
    report = {
        **labels,
        "format": "ledger-perf-rehearsal/v1",
        "verdict": verdict,
        "verdict_meaning": "protocol completion only; neither condition validity nor a gate PASS",
        "exit_code": 0 if completed else 2,
        "synthetic_transport": args.dry_run,
        "closed_file_status": status,
        "manifest_sha256": manifest_sha,
        "code_changed_during_rehearsal": changed,
        "contract_snapshot": contract.to_snapshot(),
        "contract_sha256": contract.sha256,
        "build_preflight": build_preflight,
        "failure": failure,
        "infra": capture.infra if capture else [],
        "preflight": capture.preflight if capture else [],
        "meta": capture.meta if capture else {},
        "requests": capture.requests if capture else [],
        "telemetry": capture.telemetry if capture else {},
        "evidence": (capture.evidence_document | labels) if capture and capture.evidence else None,
        "core_result": result,
        "total_wall_s": wall_seconds,
        "journal_sizes_bytes": {journal_path.name: journal_size},
        "journal_sha256": file_sha256(journal_path),
    }
    _write(out / "rehearsal.json", report)
    _say(f"verdict: {verdict}; {'SHORT' if args.short else 'FULL'}; exit {report['exit_code']}")
    _say("Completion is not condition validity; inspect the unchanged core decision and all guard reasons.")
    if result is not None:
        _say("core reasons (unbound rehearsal): " + ", ".join(result["decision"]["reasons"]))
    if failure:
        _say(f"failure: {failure}")
    columns = (
        "samples",
        "first_sample_after_s",
        "max_receipt_gap_s",
        "mean_period_s",
        "p95_period_s",
        "tail_gap_s",
        "failure",
    )
    _say("channel | " + " | ".join(columns))
    for channel in ("gpu", "host", "residency"):
        row = report["telemetry"].get(channel, {})
        _say(channel + " | " + " | ".join(str(row.get(key)) for key in columns))
    _say("owner activity: " + json.dumps(report["meta"].get("owner_activity", {}), sort_keys=True))
    _say(f"total wall time: {wall_seconds:.3f} s")
    _say(f"journal sizes on disk: {journal_path.name} = {journal_size} bytes")
    _say(f"manifest sha256: {manifest_sha}; contract sha256: {contract.sha256}")
    _say(f"{REHEARSAL_LABEL}; written to {out}")
    return report["exit_code"]
