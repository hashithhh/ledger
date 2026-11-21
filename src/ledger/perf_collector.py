"""Run 8B Gate 2: explicit, injected collection; importing this module performs no I/O.

Recorded fixtures/fakes are CORRECTNESS ONLY, never L8/L9/L10 evidence. No
baseline, expected residency or memory interval is inferred here. Residency
uses ollama-ps-text/v1 for BOTH freezing and replay, at reported precision.
Field provenance/limitations: docs/results/run8b-gate2-collector.md.
"""

from __future__ import annotations

import base64
import json
import math
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from ledger.perf_contract import PLATFORM_LINUX, PerfContract, Residency, readable_text
from ledger.perf_gate import DecodeRecord, InvalidMeasurement, ResidencySample, decode_rate

RESIDENCY_SOURCE = "ollama-ps-text/v1"
# Amendment 5 section 6: Ollama 0.40.16 adds RUNNER (`ollama-ps-1-loaded.txt:1`), which is part of the
# pinned residency text on Linux, so the representation gets its own version tag.
LINUX_RESIDENCY_SOURCE = "ollama-ps-text/v2"
PS_KEYS = ("NAME", "ID", "SIZE", "PROCESSOR", "CONTEXT", "UNTIL")
LINUX_PS_KEYS = ("NAME", "ID", "SIZE", "PROCESSOR", "CONTEXT", "RUNNER", "UNTIL")
# The runner the probe recorded (`ollama-ps-1-loaded.txt:2`, `api-ps-1-loaded.json:1`).
LINUX_PS_RUNNER = "llamacpp"


def residency_source(contract: PerfContract) -> str:
    return LINUX_RESIDENCY_SOURCE if contract.platform == PLATFORM_LINUX else RESIDENCY_SOURCE


def strict_json(raw: bytes | str) -> dict:
    def constant(value):
        raise ValueError("nonfinite JSON")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def finite_float(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("nonfinite JSON number")
        return result

    try:
        result = json.loads(raw, parse_constant=constant, parse_float=finite_float, object_pairs_hook=pairs)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InvalidMeasurement("invalid_json") from exc
    if not isinstance(result, dict):
        raise InvalidMeasurement("invalid_chunk")
    return result


def model_name(value: str) -> str:
    """The fixture's untagged request names correspond to :latest ps names."""
    if not readable_text(value):
        raise InvalidMeasurement("model_unreadable")
    return value if ":" in value.rsplit("/", 1)[-1] else value + ":latest"


def _uint(value: object, *, positive: bool = False) -> int:
    if type(value) is not int or value < int(positive):
        raise InvalidMeasurement("integer_field_unreadable")
    return value


def parse_api_ps(raw: bytes | str, contract: PerfContract, *, require_loaded: bool = True) -> dict | None:
    """VERIFIED fixture fields only; size is NOT tags.size or whole-GPU memory.

    Equal size_vram/size corroborates full GPU residency (fixture + owner note).
    No processor split is invented from those bytes. CLI text is authoritative.
    """
    body = strict_json(raw)
    models = body.get("models")
    if not isinstance(models, list) or any(not isinstance(m, dict) for m in models):
        raise InvalidMeasurement("ps_unreadable")
    selected = []
    for entry in models:
        if not readable_text(entry.get("name")) or not readable_text(entry.get("model")):
            raise InvalidMeasurement("ps_unreadable")
        if model_name(entry["name"]) != model_name(entry["model"]):
            raise InvalidMeasurement("ps_model_ambiguous")
        if model_name(entry["name"]) == model_name(contract.model):
            selected.append(entry)
    if not selected and not require_loaded:
        return None
    if len(selected) != 1:
        raise InvalidMeasurement("model_not_loaded_or_ambiguous")
    entry = selected[0]
    if entry.get("digest") != contract.model_digest:
        raise InvalidMeasurement("model_digest_changed")
    if _uint(entry.get("context_length"), positive=True) != contract.num_ctx:
        raise InvalidMeasurement("context_changed")
    size, vram = _uint(entry.get("size"), positive=True), _uint(entry.get("size_vram"))
    if vram > size:
        raise InvalidMeasurement("ps_size_unreadable")
    return entry


@dataclass(frozen=True, slots=True)
class TextResidency:
    residency: Residency
    raw_fields: dict[str, str]


def parse_ollama_ps(
    raw: bytes | str,
    contract: PerfContract,
    *,
    require_loaded: bool = True,
) -> TextResidency | None:
    """Exact captured CLI format; never fall back to API or GPU memory.

    Windows contracts read the six-column 0.35.1 layout. Linux contracts read the seven-column
    0.40.16 layout (Amendment 5 section 6, section 9 item 13), refuse any RUNNER but the recorded
    `llamacpp`, and carry it in the processor text. Each platform refuses the other's layout.
    Mixed split format is official v0.35.1 cmd/cmd.go, not present in the fixture:
    https://github.com/ollama/ollama/blob/v0.35.1/cmd/cmd.go
    Mixed-residency runtime output is UNVERIFIED (fixture); do not infer tolerance.
    """
    try:
        text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        linux = contract.platform == PLATFORM_LINUX
        keys = LINUX_PS_KEYS if linux else PS_KEYS
        if not lines or tuple(re.split(r"\s{2,}", lines[0])) != keys:
            raise InvalidMeasurement("ps_text_unreadable")
        selected = []
        for line in lines[1:]:
            values = re.split(r"\s{2,}", line, maxsplit=len(keys) - 1)
            if len(values) != len(keys):
                raise InvalidMeasurement("ps_text_unreadable")
            fields = dict(zip(keys, values, strict=True))
            if model_name(fields["NAME"]) == model_name(contract.model):
                selected.append(fields)
        if not selected and not require_loaded:
            return None
        if len(selected) != 1:
            raise InvalidMeasurement("model_not_loaded_or_ambiguous")
        fields = selected[0]
        if fields["ID"] != contract.model_digest[:12]:
            raise InvalidMeasurement("model_digest_changed")
        if fields["CONTEXT"] != str(contract.num_ctx):
            raise InvalidMeasurement("context_changed")
        if re.fullmatch(r"\d+(?:\.\d+)? (?:B|KB|MB|GB|TB)", fields["SIZE"]) is None:
            raise InvalidMeasurement("ps_text_unreadable")
        split = fields["PROCESSOR"]
        mixed = re.fullmatch(r"(\d+)%/(\d+)% CPU/GPU", split)
        if split not in {"100% GPU", "100% CPU"} and not (
            mixed
            and sum(map(int, mixed.groups())) == 100
            and all(0 <= int(value) <= 100 for value in mixed.groups())
        ):
            raise InvalidMeasurement("ps_text_unreadable")
        source = residency_source(contract)
        if linux:
            if fields["RUNNER"] != LINUX_PS_RUNNER:
                raise InvalidMeasurement("ps_runner_changed")
            split = f"{split};runner={fields['RUNNER']}"
        return TextResidency(Residency(f"{source}:{split}", f"{source}:{fields['SIZE']}"), fields)
    except (UnicodeError, AttributeError, TypeError) as exc:
        raise InvalidMeasurement("ps_text_unreadable") from exc


class JsonlJournal:
    """Append raw collection records; no file is opened until a record is written.

    Writes happen after each request/capture, never between response objects.
    This records collector artifacts; Ledger API/audit ingestion is Gate 3.
    """

    def __init__(self, path: str | Path):
        self.path, self._lock = Path(path), threading.Lock()

    def write(self, record: dict) -> None:
        data = json.dumps(record, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n"
        with self._lock, self.path.open("a", encoding="utf-8", newline="\n") as output:
            output.write(data)


@dataclass(frozen=True, slots=True)
class ResponseChunk:
    received_at: float
    payload: dict


@dataclass(frozen=True, slots=True)
class CollectedRequest:
    contract_sha256: str
    registration_commit: str
    prompt_id: str
    phase: str
    request: dict
    started_at: float
    ended_at: float
    first_chunk_at: float | None
    first_chunk_kind: str | None
    first_text_at: float | None
    chunks: tuple[ResponseChunk, ...]
    terminal: dict | None
    raw_response: bytes
    http_status: int | None
    error: str | None

    @property
    def exit_code(self) -> int | None:
        return 2 if self.error else None  # A collector never publishes pass/regression.

    @property
    def time_to_first_chunk_s(self) -> float | None:
        return None if self.first_chunk_at is None else self.first_chunk_at - self.started_at

    def as_decode_record(self) -> DecodeRecord:
        terminal = self.terminal or {}
        return DecodeRecord(
            self.prompt_id,
            terminal.get("eval_count"),
            terminal.get("eval_duration"),
            self.started_at,
            self.ended_at,
            done=self.error is None and terminal.get("done") is True,
            phase=self.phase,
        )

    def artifact(self) -> dict:
        result = asdict(self)
        result.pop("raw_response")
        result.update(
            kind="generate",
            clock="perf_counter",
            raw_response_b64=base64.b64encode(self.raw_response).decode(),
            client={
                "implementation": "ledger-perf-collector/v1",
                "httpx_version": httpx.__version__,
                "buffering": "iter_raw; UTF-8 NDJSON framed before JSON parsing; no mid-request file writes",
                "compression": "identity",
                "retries": 0,
            },
            collected_at_utc=datetime.now(UTC).isoformat(),
        )
        return result


@dataclass(frozen=True, slots=True)
class ResidencyCapture:
    started_at: float
    ended_at: float
    api_raw: bytes
    cli_raw: str
    api_model: dict | None
    residency: Residency | None
    error: str | None
    cli_stderr: str = ""
    cli_exit_code: int | None = None
    api_http_status: int | None = None

    @property
    def exit_code(self) -> int | None:
        return 2 if self.error else None

    def as_sample(self) -> ResidencySample:
        own = self.residency
        return ResidencySample(
            self.ended_at, own.processor_split if own else None, own.model_size if own else None
        )


class MetadataError(InvalidMeasurement):
    def __init__(self, reason: str, raw: bytes, status: int | None):
        super().__init__(reason)
        self.raw, self.status = raw, status


class OllamaCollector:
    def __init__(
        self,
        contract: PerfContract,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.perf_counter,
        journal: JsonlJournal | None = None,
        runner=None,
    ):
        self.contract, self.clock, self.journal = contract, clock, journal
        if runner is None:
            from ledger.perf_telemetry import run_command

            runner = run_command
        self.runner = runner
        self.http = httpx.Client(
            base_url="http://127.0.0.1:11434",
            transport=transport,
            timeout=contract.guards.request_timeout_s,
            follow_redirects=False,
            trust_env=False,
            headers={"Accept-Encoding": "identity"},
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.http.close()

    def _now(self) -> float:
        result = self.clock()
        if type(result) not in (int, float) or not math.isfinite(result):
            raise InvalidMeasurement("clock_unreadable")
        return float(result)

    def generate(
        self, prompt_id: str, prompt: str, *, phase: str = "steady", stream: bool | None = None
    ) -> CollectedRequest:
        contract = self.contract
        stream = contract.stream if stream is None else stream
        body = {
            "model": contract.model,
            "prompt": prompt,
            "stream": stream,
            "raw": contract.raw,
            "keep_alive": contract.keep_alive,
            "options": {
                "seed": contract.seed,
                "temperature": contract.temperature,
                "num_predict": contract.num_predict,
                "num_ctx": contract.num_ctx,
                "num_gpu": contract.num_gpu,
            },
        }
        chunks, raw, pending = [], bytearray(), bytearray()
        first_at = first_kind = first_text = terminal = status = error = None
        started = self._now()  # perf_counter immediately before HTTP; never server created_at.

        def consume(line: bytes):
            nonlocal first_at, first_kind, first_text, terminal
            if not line.strip():
                return
            if terminal is not None:
                raise InvalidMeasurement("data_after_terminal")
            payload = strict_json(line)
            if "error" in payload:
                raise InvalidMeasurement("server_error")
            if type(payload.get("done")) is not bool:
                raise InvalidMeasurement("invalid_chunk")
            if model_name(payload.get("model")) != model_name(contract.model):
                raise InvalidMeasurement("model_changed")
            for key in ("response", "thinking"):
                # thinking is UNVERIFIED (fixture); preserve if present, never count tokens from it.
                if key in payload and not isinstance(payload[key], str):
                    raise InvalidMeasurement("invalid_chunk")
            received = self._now()
            chunks.append(ResponseChunk(received, payload))
            if stream and first_at is None:
                first_at = received
                first_kind = (
                    "thinking"
                    if payload.get("thinking")
                    else "response"
                    if payload.get("response")
                    else "empty"
                )
            if stream and first_text is None and payload.get("response"):
                first_text = received
            if payload["done"]:
                terminal = payload
                try:
                    decode_rate(payload.get("eval_count"), payload.get("eval_duration"))
                except InvalidMeasurement as exc:
                    raise InvalidMeasurement("invalid_metrics") from exc

        try:
            if (
                not all(readable_text(value) for value in (prompt_id, prompt, phase))
                or type(stream) is not bool
            ):
                raise InvalidMeasurement("invalid_request")
            if stream is False and phase in {"cold", "warmup", "steady"}:
                raise InvalidMeasurement("unsupported_protocol")
            with self.http.stream("POST", "/api/generate", json=body) as response:
                status = response.status_code
                if status != 200:
                    error = "http_error"
                for data in response.iter_raw():
                    raw.extend(data)
                    if self._now() - started > contract.guards.request_timeout_s:
                        raise InvalidMeasurement("request_timeout")
                    if error:
                        continue
                    pending.extend(data)
                    if stream:
                        while b"\n" in pending:
                            line, _, remainder = pending.partition(b"\n")
                            pending[:] = remainder
                            consume(bytes(line))
                if error is None:
                    if pending.strip():
                        consume(bytes(pending))
                    if terminal is None:
                        raise InvalidMeasurement("missing_terminal")
        except httpx.TimeoutException:
            error = "request_timeout"
        except httpx.HTTPError:
            error = "transport_error"
        except InvalidMeasurement as exc:
            error = str(exc)
        ended = self._now()
        if ended < started:
            error = "clock_reversed"
        elif ended - started > contract.guards.request_timeout_s:
            error = "request_timeout"
        result = CollectedRequest(
            contract.sha256,
            contract.registration_commit,
            prompt_id,
            phase,
            body,
            started,
            ended,
            first_at,
            first_kind,
            first_text,
            tuple(chunks),
            terminal,
            bytes(raw),
            status,
            error,
        )
        if self.journal:
            self.journal.write(result.artifact())
        return result

    def capture_json(self, path: str) -> bytes:
        """Capture known metadata endpoints, no implicit requests or retries."""
        if path not in {"/api/version", "/api/tags", "/api/ps"}:
            raise ValueError("unsupported metadata endpoint")
        started, raw, status, error = self._now(), b"", None, None
        try:
            response = self.http.get(path, timeout=self.contract.guards.max_host_gap_s)
            raw, status = response.content, response.status_code
            if status != 200:
                raise InvalidMeasurement("http_error")
            strict_json(raw)
            return raw
        except (httpx.HTTPError, InvalidMeasurement) as exc:
            error = str(exc) if isinstance(exc, InvalidMeasurement) else type(exc).__name__
            raise MetadataError(error, raw, status) from exc
        finally:
            if self.journal:
                self.journal.write(
                    {
                        "kind": "metadata",
                        "path": path,
                        "clock": "perf_counter",
                        "started_at": started,
                        "ended_at": self._now(),
                        "http_status": status,
                        "contract_sha256": self.contract.sha256,
                        "error": error,
                        "raw_response_b64": base64.b64encode(raw).decode(),
                    }
                )

    def capture_identity(self) -> dict:
        """Explicit pre/post snapshot: full version/digest, never the short CLI ID.

        Fields are VERIFIED in api-version.json and api-tags.json. Callers must
        capture pins before/after replay; a request's claimed contract hash by
        itself is not evidence of actual server identity.
        """
        version = strict_json(self.capture_json("/api/version")).get("version")
        if version != self.contract.ollama_version:
            raise InvalidMeasurement("server_version_changed")
        models = strict_json(self.capture_json("/api/tags")).get("models")
        if not isinstance(models, list) or any(not isinstance(m, dict) for m in models):
            raise InvalidMeasurement("model_metadata_unreadable")
        selected = [m for m in models if model_name(m.get("name")) == model_name(self.contract.model)]
        if len(selected) != 1 or selected[0].get("digest") != self.contract.model_digest:
            raise InvalidMeasurement("model_digest_changed")
        return {"version": version, "model": selected[0]}

    def capture_residency(self, *, require_loaded: bool = True) -> ResidencyCapture:
        started = self._now()
        api_raw, cli_raw, api_model, own, error = b"", "", None, None, None
        cli_stderr, cli_exit_code, api_status = "", None, None
        try:
            expected = self.contract.expected_residency
            if expected and any(
                not value.startswith(residency_source(self.contract) + ":")
                for value in (expected.processor_split, expected.model_size)
            ):
                raise InvalidMeasurement("residency_representation_changed")
            api_raw = self.capture_json("/api/ps")
            api_status = 200
            api_model = parse_api_ps(api_raw, self.contract, require_loaded=require_loaded)
            completed = self.runner(("ollama", "ps"), timeout=self.contract.guards.max_host_gap_s)
            cli_raw = completed.stdout
            cli_stderr, cli_exit_code = completed.stderr, completed.returncode
            if completed.returncode:
                raise InvalidMeasurement("ps_command_failed")
            parsed = parse_ollama_ps(cli_raw, self.contract, require_loaded=require_loaded)
            if (api_model is None) != (parsed is None):
                raise InvalidMeasurement("ps_presence_inconsistent")
            own = parsed.residency if parsed else None
        except MetadataError as exc:
            api_raw, api_status, error = exc.raw, exc.status, str(exc)
        except subprocess.TimeoutExpired as exc:
            cli_raw = (
                exc.stdout.decode("utf-8", errors="replace")
                if isinstance(exc.stdout, bytes)
                else exc.stdout or ""
            )
            cli_stderr = (
                exc.stderr.decode("utf-8", errors="replace")
                if isinstance(exc.stderr, bytes)
                else exc.stderr or ""
            )
            error = "ps_timeout"
        except (httpx.HTTPError, OSError, UnicodeError) as exc:
            error = type(exc).__name__
        except InvalidMeasurement as exc:
            error = str(exc)
        result = ResidencyCapture(
            started,
            self._now(),
            api_raw,
            cli_raw,
            api_model,
            own,
            error,
            cli_stderr,
            cli_exit_code,
            api_status,
        )
        if self.journal:
            artifact = asdict(result)
            artifact.pop("api_raw")
            artifact.update(
                kind="residency",
                source=residency_source(self.contract),
                clock="perf_counter",
                contract_sha256=self.contract.sha256,
                api_raw_b64=base64.b64encode(api_raw).decode(),
            )
            self.journal.write(artifact)
        return result
