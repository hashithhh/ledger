"""Run 8B Gate 4 dry run: deterministic fake Ollama, fake processes and virtual time. CORRECTNESS ONLY.

No GPU, no Ollama, no subprocess. Telemetry lines go through the same Gate 4
parsers (LoopReader.feed) and Gate 2 parsers as a real run, on a virtual clock
that advances in 250 ms ticks. Every dry-run artifact is bound to FAKE pins
(fake model digest, fake Ollama version) that can never equal the registered
contract, and is labelled FAKE; it is never L8/L9/L10 evidence.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import httpx

from ledger.perf_collector import JsonlJournal, OllamaCollector
from ledger.perf_contract import PerfContract
from ledger.perf_evidence import document_sha256
from ledger.perf_loop import GpuLineParser, LoopReader, PeriodicSampler, Telemetry, parse_host_line
from ledger.perf_preflight import HARDWARE_QUERY, client_config_sha256
from ledger.perf_protocol import STARTUP_S, RunEnvironment
from ledger.perf_telemetry import GPU_HEADERS, UTILIZATION_HEADER

FAKE_MARK = "FAKE-DRY-RUN"
FAKE_DIGEST = hashlib.sha256(b"FAKE-DRY-RUN model").hexdigest()
FAKE_LABEL = "FAKE DRY RUN - CORRECTNESS ONLY - NOT EVIDENCE - NOT IMPORTABLE"
FAKE_IDENTITY = "fake-dry-run://ollama.exe"
# A NUL character makes the Gate 3 API refuse the record as unstorable (422), whatever its source.
FAKE_ARTIFACT_URI = "fake-dry-run://\u0000NOT-EVIDENCE"
FAKE_SHOW = {
    "modelfile": FAKE_MARK,
    "parameters": FAKE_MARK,
    "template": FAKE_MARK,
    "details": {"format": "fake"},
}
GPU_HEADER = ", ".join((*GPU_HEADERS, UTILIZATION_HEADER))  # Order of GPU_QUERY (utilization last).
ZONE = timezone(timedelta(hours=5, minutes=30))


class _Stream(httpx.SyncByteStream):
    """NDJSON delivered through iter_raw, as the collector reads a live stream."""

    def __init__(self, lines: list[bytes]):
        self.lines = lines

    def __iter__(self):
        yield from self.lines


def fake_contract() -> PerfContract:
    """Registered workload/guards with FAKE pins; unbound (an L8-style dry-run contract)."""
    base = replace(
        PerfContract(),
        ollama_version=FAKE_MARK,
        ollama_client_version=FAKE_MARK,
        model_digest=FAKE_DIGEST,
        model_export_sha256=document_sha256(FAKE_SHOW),
        power_settings_sha256=hashlib.sha256(b"FAKE-DRY-RUN power settings").hexdigest(),
        performance_mode=f"{FAKE_MARK} mode",
        process_allowlist=(FAKE_IDENTITY,),
        cuda_guard_reference=f"{FAKE_MARK} qualification",
    )
    return replace(base, client_config_sha256=client_config_sha256(base))


def is_fake(contract: PerfContract) -> bool:
    return contract.ollama_version == FAKE_MARK


@dataclass(frozen=True)
class Scenario:
    """Knobs for one dry run. *_at values count scored (steady) requests already started."""

    rate_tps: float = 60.0
    rate_factor: float = 1.0  # Applied to every generation (an injected slowdown).
    split: str = "100% GPU"
    size: str = "3.9 GB"
    loaded_memory_mib: int = 4400
    idle_memory_mib: int = 630
    idle_temperature_c: int = 34
    load_temperature_c: int = 52
    free_ram_gib: float = 4.5
    ac_online: bool = True
    power_scheme_guid: str | None = None  # None: the contract's GUID.
    split_change_at: int | None = None
    memory_excursion_at: int | None = None
    ac_offline_at: int | None = None
    gpu_stall_at: int | None = None
    timeout_at: int | None = None
    keep_loaded: bool = False  # Unload is ignored (model never leaves).
    prefill_cached_count: int | None = 0  # None simulates a missing terminal cache counter.
    # The injected L9 arm: any contract whose num_gpu is not the registered -1.
    injected_factor: float = 0.8
    injected_split: str = "37%/63% CPU/GPU"
    injected_memory_mib: int = 3250


class VirtualEnv:
    """Virtual clock + fake Ollama/processes for one dry-run session."""

    def __init__(
        self,
        contract: PerfContract,
        scenario: Scenario,
        *,
        utc_start: datetime,
        boot_time: datetime,
        origin: float = 1000.0,
    ):
        self.contract, self.scenario = contract, scenario
        self.now = self.origin = origin  # A distinct origin per session keeps evidence hashes distinct.
        self.utc_start, self.boot_time = utc_start, boot_time
        self.loaded = self.busy = False
        self.last_busy_end = float("-inf")
        self.scored = 0
        self.telemetry: Telemetry | None = None
        self.next_gpu = self.next_host = self.next_res = self.now

    def clock(self) -> float:
        return self.now

    def wall(self) -> datetime:
        return self.utc_start + timedelta(seconds=self.now - self.origin)

    def utc(self) -> str:
        return self.wall().isoformat()

    def sleep(self, seconds: float) -> None:
        end = self.now + max(0.0, seconds)
        while self.telemetry is not None:
            tick = min(self.next_gpu, self.next_host, self.next_res)
            if tick > end:
                break
            self.now = tick
            if tick == self.next_gpu:
                self._gpu_line()
                self.next_gpu += 0.25
            if tick == self.next_host:
                self.telemetry.host.feed(self._host_line(), self.now)
                self.next_host += 1.0
            if tick == self.next_res:
                self.telemetry.residency.capture_once()
                self.next_res += 1.0
        self.now = end

    def _gpu_line(self) -> None:
        s = self.scenario
        if s.gpu_stall_at is not None and self.scored >= s.gpu_stall_at:
            return  # The loop process went quiet; LoopReader.check latches gpu_stalled.
        if self.telemetry.gpu.parse_line.header is None:
            self.telemetry.gpu.feed(GPU_HEADER, self.now)
        loaded_memory = s.injected_memory_mib if self._injected() else s.loaded_memory_mib
        memory = loaded_memory if self.loaded else s.idle_memory_mib
        if self.loaded and s.memory_excursion_at is not None and self.scored >= s.memory_excursion_at:
            memory += 500
        hot = self.loaded and self.busy
        warm = self.busy or self.now - self.last_busy_end < 30  # Cools 30 s after the last request.
        fields = (
            self.wall().strftime("%Y/%m/%d %H:%M:%S.%f")[:-3],
            "P0" if hot else "P8",
            "2600 MHz" if hot else "210 MHz",
            f"{self.contract.guards.memory_clock_mhz} MHz" if hot else "405 MHz",
            "60.00 W" if hot else "1.50 W",
            str(s.load_temperature_c if warm else s.idle_temperature_c),
            f"{memory} MiB",
            f"{self.contract.gpu_memory_mib} MiB",
            "0x0000000000000004" if hot else "0x0000000000000001",
            "95 %" if hot else "1 %",
        )
        self.telemetry.gpu.feed(", ".join(fields), self.now)

    def _host_line(self) -> str:
        s = self.scenario
        offline = s.ac_offline_at is not None and self.scored >= s.ac_offline_at
        utilization = 90.0 if self.busy else 0.5
        return json.dumps(
            {
                "captured_at": self.utc(),
                "ac_online": s.ac_online and not offline,
                "power_scheme_guid": s.power_scheme_guid or self.contract.power_scheme_guid,
                "power_settings_sha256": self.contract.power_settings_sha256,
                "free_ram_gib": s.free_ram_gib,
                "process_identities": [FAKE_IDENTITY],
                "engines": [
                    {
                        "identity": FAKE_IDENTITY,
                        "engine": "3D",
                        "utilization_pct": utilization,
                        "is_ollama": True,
                    }
                ],
                "counters_readable": True,
                "cpu_utilization_pct": 5.0,
                "error": None,
            }
        )

    def _injected(self) -> bool:
        return self.contract.num_gpu != -1

    def _split(self) -> str:
        s = self.scenario
        if s.split_change_at is not None and self.scored >= s.split_change_at:
            return "63%/37% CPU/GPU"
        return s.injected_split if self._injected() else s.split

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, c = request.url.path, self.contract
        name = c.model + ":latest"
        if request.method == "GET" and path == "/api/version":
            return httpx.Response(200, json={"version": FAKE_MARK})
        if request.method == "GET" and path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": name, "digest": FAKE_DIGEST}]})
        if request.method == "GET" and path == "/api/ps":
            entry = {
                "name": name,
                "model": name,
                "digest": FAKE_DIGEST,
                "context_length": c.num_ctx,
                "size": 4_200_000_000,
                "size_vram": 4_200_000_000,
            }
            return httpx.Response(200, json={"models": [entry] if self.loaded else []})
        if request.method == "POST" and path == "/api/show":
            return httpx.Response(200, json=FAKE_SHOW)
        if request.method == "POST" and path == "/api/generate":
            body = json.loads(request.content)
            if "prompt" not in body and body.get("keep_alive") == 0:
                self.loaded = self.loaded and self.scenario.keep_loaded
                return httpx.Response(
                    200, json={"model": c.model, "response": "", "done": True, "done_reason": "unload"}
                )
            return self._generate(body, request)
        return httpx.Response(404, json={"error": "FAKE: unsupported endpoint"})

    def _generate(self, body: dict, request: httpx.Request) -> httpx.Response:
        s, c = self.scenario, self.contract
        steady = body["prompt"][:1].isdigit()  # Scored prompts start with "{a}:{j:02d}".
        index = self.scored
        if steady:
            self.scored += 1
        cold = not self.loaded
        self.loaded = self.busy = True
        if steady and s.timeout_at is not None and index >= s.timeout_at:
            self.sleep(c.guards.request_timeout_s + 1)
            self.busy, self.last_busy_end = False, self.now
            raise httpx.ReadTimeout("FAKE: stalled connection", request=request)
        count = body["options"]["num_predict"]
        factor = s.rate_factor * (s.injected_factor if self._injected() else 1.0)
        duration_ns = round(count / (s.rate_tps * factor) * 1e9)
        self.sleep(duration_ns / 1e9 + 0.2 + (2.0 if cold else 0.0))
        self.busy, self.last_busy_end = False, self.now
        chunks = [{"model": c.model, "response": "fake ", "done": False} for _ in range(3)]
        chunks.append(
            {
                "model": c.model,
                "response": "",
                "done": True,
                "done_reason": "length",
                "eval_count": count,
                "eval_duration": duration_ns,
                "prompt_eval_count": 40,
                "prompt_eval_duration": 20_000_000,
            }
        )
        if body["options"]["num_predict"] == c.prefill_num_predict:
            chunks[-1]["prompt_eval_count"] = 2000
            if s.prefill_cached_count is not None:
                chunks[-1]["prompt_eval_cached_count"] = s.prefill_cached_count
        lines = [json.dumps(x).encode() + b"\n" for x in chunks]
        return httpx.Response(200, stream=_Stream(lines))

    def runner(self, argv: tuple[str, ...], *, timeout: float) -> subprocess.CompletedProcess:
        c = self.contract
        if argv == ("ollama", "ps"):
            rows = ["NAME    ID    SIZE    PROCESSOR    CONTEXT    UNTIL"]
            if self.loaded:
                rows.append(
                    f"{c.model}:latest    {FAKE_DIGEST[:12]}    {self.scenario.size}    "
                    f"{self._split()}    {c.num_ctx}    9 minutes from now"
                )
            return subprocess.CompletedProcess(argv, 0, "\n".join(rows) + "\n", "")
        if argv == ("ollama", "--version"):
            return subprocess.CompletedProcess(argv, 0, f"ollama version is {FAKE_MARK}\n", "")
        if argv == HARDWARE_QUERY:
            text = (
                f"{c.gpu_name}, {c.driver_version}, {c.gpu_memory_mib} MiB, "
                f"{c.power_default_limit_w:.2f} W, {c.power_max_limit_w:.2f} W\n"
            )
            return subprocess.CompletedProcess(argv, 0, text, "")
        if argv and argv[0] == "powershell.exe":  # Gate 2 capture_conditions (record-only extras).
            conditions = {
                "captured_at": self.utc(),
                "boot_time": self.boot_time.isoformat(),
                "free_ram_gib": self.scenario.free_ram_gib,
                "ollama_processes": [{"name": "ollama", "id": 4242, "start": self.boot_time.isoformat()}],
                "battery_status": 2,
                "power_scheme": f"Power Scheme GUID: {c.power_scheme_guid}  (FAKE)",
            }
            return subprocess.CompletedProcess(argv, 0, json.dumps(conditions), "")
        return subprocess.CompletedProcess(argv, 1, "", f"FAKE: unsupported command {argv!r}")

    def environment(self, contract: PerfContract, checklist, journal: JsonlJournal | None) -> RunEnvironment:
        """Fresh telemetry per run; channels are fed by the virtual clock, never spawned."""
        self.contract = contract
        rules = contract.guards
        transport = httpx.MockTransport(self.handler)
        kw = {"transport": transport, "clock": self.clock, "journal": journal, "runner": self.runner}
        collector, residency = OllamaCollector(contract, **kw), OllamaCollector(contract, **kw)
        gpu = LoopReader(
            "gpu",
            ("FAKE-nvidia-smi",),
            GpuLineParser(),
            max_gap_s=rules.max_gpu_gap_s,
            startup_s=STARTUP_S,
            clock=self.clock,
            journal=journal,
        )
        host = LoopReader(
            "host",
            ("FAKE-powershell",),
            parse_host_line,
            max_gap_s=rules.max_host_gap_s,
            startup_s=STARTUP_S,
            clock=self.clock,
            journal=journal,
        )
        sampler = PeriodicSampler(
            "residency",
            residency.capture_residency,
            period_s=rules.host_period_s,
            max_gap_s=rules.max_host_gap_s,
            startup_s=STARTUP_S,
            clock=self.clock,
            sleep=self.sleep,
            journal=journal,
        )
        self.telemetry = Telemetry(gpu, host, sampler)
        self.next_gpu = self.next_host = self.next_res = self.now
        return RunEnvironment(
            contract,
            collector,
            self.telemetry,
            checklist,
            self.runner,
            self.clock,
            self.sleep,
            self.utc,
            journal=journal,
            fake=True,
            spawn=False,
        )
