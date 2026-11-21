"""CORRECTNESS ONLY: recorded responses and injected clocks/transports; no Ollama calls."""

import hashlib
import json
import subprocess
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from ledger.perf_collector import JsonlJournal, OllamaCollector, parse_api_ps, parse_ollama_ps
from ledger.perf_contract import PerfContract
from ledger.perf_gate import InvalidMeasurement

FIXTURES = Path(__file__).parent / "fixtures" / "perf" / "owner-20261016"


def fixture(name):
    return (FIXTURES / name).read_bytes()


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class Stream(httpx.SyncByteStream):
    def __init__(self, chunks, clock, *, step=0.1, error=None):
        self.chunks, self.clock, self.step, self.error = chunks, clock, step, error
        self.closed = False

    def __iter__(self):
        for chunk in self.chunks:
            self.clock.now += self.step
            yield chunk
        if self.error:
            raise self.error

    def close(self):
        self.closed = True


def collector(chunks, *, status=200, step=0.1, error=None, journal=None):
    clock, requests = Clock(), []
    stream = Stream(chunks, clock, step=step, error=error)

    def respond(request):
        requests.append(request)
        return httpx.Response(status, stream=stream)

    instance = OllamaCollector(
        PerfContract.windows(), transport=httpx.MockTransport(respond), clock=clock, journal=journal
    )
    return instance, requests, stream


def test_owner_fixtures_are_byte_identical_to_their_manifest():
    manifest = json.loads(fixture("sha256.json"))
    assert len(manifest) == 12
    for name, digest in manifest.items():
        assert hashlib.sha256(fixture(name)).hexdigest() == digest


def test_stream_fixture_preserves_raw_records_terminal_and_integer_units():
    raw = fixture("generate-stream-response.ndjson")
    lines = raw.splitlines(keepends=True)
    with collector(lines)[0] as client:
        result = client.generate("a1-p01", "SYNTHETIC prompt")
    assert result.error is None and result.exit_code is None
    assert result.raw_response == raw
    assert len(result.chunks) == len(lines) == 61
    assert result.terminal["eval_count"] == 60
    assert result.terminal["eval_duration"] == 938086000
    assert result.terminal["prompt_eval_cached_count"] == 12
    assert result.chunks[0].payload["response"] == "The"
    assert result.first_chunk_kind == "response"
    assert result.first_chunk_at == pytest.approx(100.1)
    assert result.time_to_first_chunk_s == pytest.approx(0.1)
    assert result.as_decode_record().eval_duration_ns == 938086000
    assert result.as_decode_record().done is True


def test_nonstream_fixture_has_no_streaming_first_chunk_metric():
    raw = fixture("generate-nonstream-response.json")
    client, requests, stream = collector([raw])
    with client:
        result = client.generate("diagnostic", "SYNTHETIC prompt", phase="diagnostic", stream=False)
    assert result.error is None and result.terminal["eval_count"] == 60
    assert result.terminal["prompt_eval_cached_count"] == 3
    assert result.first_chunk_at is None and result.time_to_first_chunk_s is None
    assert json.loads(requests[0].content)["stream"] is False
    assert stream.closed


def test_effective_request_uses_contract_pins_never_fixture_num_predict():
    client, requests, _ = collector(fixture("generate-stream-response.ndjson").splitlines(keepends=True))
    with client:
        result = client.generate("a1-p01", "SYNTHETIC prompt")
    body = json.loads(requests[0].content)
    assert body == {
        "model": PerfContract.windows().model,
        "prompt": "SYNTHETIC prompt",
        "stream": True,
        "raw": False,
        "keep_alive": "10m",
        "options": {"seed": 1, "temperature": 0.0, "num_predict": 400, "num_ctx": 8192, "num_gpu": -1},
    }
    assert "context" not in body and result.contract_sha256 == PerfContract.windows().sha256


def test_partial_utf8_and_ndjson_objects_are_timed_when_complete_and_valid():
    terminal = fixture("generate-nonstream-response.json")
    first = '{"model":"ledger-judge-qwen3-4b-8k","response":"Ω","done":false}\n'.encode()
    split = first.index("Ω".encode()) + 1
    client, _, _ = collector([first[:split], first[split:], terminal])
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.error is None and result.chunks[0].payload["response"] == "Ω"
    assert result.time_to_first_chunk_s == pytest.approx(0.2)


@pytest.mark.parametrize("kind,field,value", [("empty", "response", ""), ("thinking", "thinking", "FAKE")])
def test_first_complete_empty_or_thinking_object_counts_without_token_latency(kind, field, value):
    first = json.dumps({"model": PerfContract.windows().model, "done": False, field: value}).encode() + b"\n"
    client, _, _ = collector([first, fixture("generate-nonstream-response.json")])
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.error is None and result.first_chunk_kind == kind
    assert result.time_to_first_chunk_s == pytest.approx(0.1)


@pytest.mark.parametrize(
    "body,reason",
    [
        (b"", "missing_terminal"),
        (b"\n\r\n", "missing_terminal"),
        (b'{"done":', "invalid_json"),
        (b"[]\n", "invalid_chunk"),
        (b'{"done":NaN}\n', "invalid_json"),
        (b'{"done":false,"done":true}\n', "invalid_json"),
        (b'{"error":"FAKE server error"}\n', "server_error"),
        (b'{"model":"wrong-model","done":false}\n', "model_changed"),
    ],
)
def test_bad_or_empty_streams_are_infrastructure_and_never_pass(body, reason):
    client, requests, stream = collector([body])
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.exit_code == 2 and result.error == reason
    assert not result.as_decode_record().done
    assert result.raw_response == body and len(requests) == 1 and stream.closed


@pytest.mark.parametrize("bad", [None, 0, -1, True, "60", 1.5, float("nan"), float("inf")])
@pytest.mark.parametrize("field", ["eval_count", "eval_duration"])
def test_invalid_terminal_metrics_cannot_become_a_slow_score(field, bad):
    body = json.loads(fixture("generate-nonstream-response.json"))
    body[field] = bad
    raw = json.dumps(body).encode()
    client, _, _ = collector([raw])
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt", phase="diagnostic", stream=False)
    assert result.exit_code == 2 and not result.as_decode_record().done


@pytest.mark.parametrize("suffix", [b"garbage", b"{}\n", fixture("generate-nonstream-response.json")])
def test_records_after_terminal_are_not_silently_ignored(suffix):
    client, _, _ = collector([fixture("generate-nonstream-response.json") + b"\n", suffix])
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.exit_code == 2


@pytest.mark.parametrize("error", [httpx.ReadTimeout("FAKE"), httpx.ReadError("FAKE reset")])
def test_connection_failure_preserves_partial_stream_and_does_not_retry(error):
    first = fixture("generate-stream-response.ndjson").splitlines(keepends=True)[0]
    client, requests, _ = collector([first], error=error)
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.exit_code == 2 and result.raw_response == first
    assert len(result.chunks) == 1 and len(requests) == 1


@pytest.mark.parametrize("status", [301, 400, 429, 500])
def test_http_errors_are_not_retried_or_redirected(status):
    client, requests, _ = collector([b"FAKE error body"], status=status)
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.exit_code == 2 and result.error == "http_error"
    assert result.http_status == status and len(requests) == 1


def test_elapsed_timeout_uses_injected_monotonic_clock_not_server_created_at():
    client, _, _ = collector([fixture("generate-nonstream-response.json")], step=120.01)
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.exit_code == 2 and result.error == "request_timeout"


def test_raw_request_and_partial_failure_are_written_as_structured_data(tmp_path):
    path = tmp_path / "requests.jsonl"
    journal = JsonlJournal(path)
    client, _, _ = collector([b'{"done":'], journal=journal)
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["kind"] == "generate" and stored["error"] == result.error
    assert stored["clock"] == "perf_counter" and stored["contract_sha256"] == PerfContract.windows().sha256
    assert stored["raw_response_b64"] and stored["request"]["prompt"] == "SYNTHETIC prompt"
    assert stored["started_at"] == 100 and stored["ended_at"] >= stored["started_at"]


def test_api_ps_is_captured_without_inventing_a_processor_split_or_expected_value():
    observed = parse_api_ps(fixture("api-ps-loaded.json"), PerfContract.windows())
    assert observed["size"] == observed["size_vram"] == 3873366343
    assert observed["context_length"] == 8192
    assert (
        PerfContract.windows().expected_residency is None
        and PerfContract.windows().loaded_memory_interval is None
    )


def test_text_ps_is_one_versioned_representation_for_freezing_and_replay():
    row = parse_ollama_ps(fixture("ollama-ps.txt"), PerfContract.windows())
    assert row.residency.processor_split == "ollama-ps-text/v1:100% GPU"
    assert row.residency.model_size == "ollama-ps-text/v1:3.9 GB"
    frozen = replace(PerfContract.windows(), expected_residency=row.residency)
    assert parse_ollama_ps(fixture("ollama-ps.txt"), frozen).residency == frozen.expected_residency
    changed = fixture("ollama-ps.txt").replace(b"3.9 GB", b"4.0 GB")
    assert parse_ollama_ps(changed, frozen).residency != frozen.expected_residency


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"N/A",
        b"NAME ID SIZE PROCESSOR CONTEXT UNTIL\n",
        fixture("ollama-ps.txt").replace(b"100% GPU", b"Unknown "),
    ],
)
def test_unreadable_text_residency_never_assumes_api_full_gpu_match(raw):
    with pytest.raises(InvalidMeasurement):
        parse_ollama_ps(raw, PerfContract.windows())


def test_ps_capture_retains_both_sources_but_only_text_produces_residency():
    clock, calls = Clock(), []

    def run(argv, *, timeout):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, fixture("ollama-ps.txt").decode(), "")

    with OllamaCollector(
        PerfContract.windows(),
        clock=clock,
        runner=run,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=fixture("api-ps-loaded.json"))),
    ) as client:
        result = client.capture_residency()
    assert result.error is None and result.residency.processor_split.endswith("100% GPU")
    assert result.api_model["size_vram"] == 3873366343 and calls == [("ollama", "ps")]


def test_failed_cli_capture_remains_unreadable_even_if_api_sizes_match():
    def run(argv, *, timeout):
        return subprocess.CompletedProcess(argv, 1, "", "FAKE error")

    with OllamaCollector(
        PerfContract.windows(),
        runner=run,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=fixture("api-ps-loaded.json"))),
    ) as client:
        result = client.capture_residency()
    assert result.exit_code == 2 and result.residency is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("digest", "e" * 64),
        ("context_length", 4096),
        ("size_vram", None),
        ("size", 0),
        ("size_vram", 99999999999),
    ],
)
def test_unreadable_or_wrong_api_pins_are_infrastructure(field, value):
    body = json.loads(fixture("api-ps-loaded.json"))
    body["models"][0][field] = value
    with pytest.raises(InvalidMeasurement):
        parse_api_ps(json.dumps(body).encode(), PerfContract.windows())


def test_empty_ps_model_list_verifies_unloaded_only_when_explicitly_requested():
    assert parse_api_ps(b'{"models":[]}', PerfContract.windows(), require_loaded=False) is None
    with pytest.raises(InvalidMeasurement):
        parse_api_ps(b'{"models":[]}', PerfContract.windows())


def test_residency_command_timeout_is_recorded_as_infrastructure():
    def run(argv, *, timeout):
        raise subprocess.TimeoutExpired(argv, timeout)

    with OllamaCollector(
        PerfContract.windows(),
        runner=run,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=fixture("api-ps-loaded.json"))),
    ) as client:
        result = client.capture_residency()
    assert result.exit_code == 2 and result.residency is None and result.api_raw


def test_secondary_cached_count_unavailable_does_not_erase_valid_decode():
    body = json.loads(fixture("generate-nonstream-response.json"))
    body.pop("prompt_eval_cached_count")
    client, _, _ = collector([json.dumps(body).encode()])
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.error is None and result.as_decode_record().done


def test_metadata_capture_verifies_fixture_version_and_full_tag_digest():
    seen = []

    def respond(request):
        seen.append(request.url.path)
        return httpx.Response(
            200,
            content=fixture("api-version.json" if request.url.path == "/api/version" else "api-tags.json"),
        )

    with OllamaCollector(PerfContract.windows(), transport=httpx.MockTransport(respond)) as client:
        metadata = client.capture_identity()
    assert (
        metadata["version"] == "0.35.1" and metadata["model"]["digest"] == PerfContract.windows().model_digest
    )
    assert metadata["model"]["size"] == 2497293446  # Disk bytes, distinct from resident ps size.
    assert seen == ["/api/version", "/api/tags"]


@pytest.mark.parametrize("changed", ["version", "digest"])
def test_metadata_identity_changes_are_not_silently_accepted(changed):
    def respond(request):
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "FAKE-other" if changed == "version" else "0.35.1"})
        body = json.loads(fixture("api-tags.json"))
        body["models"][1]["digest"] = "e" * 64
        return httpx.Response(200, json=body)

    with OllamaCollector(PerfContract.windows(), transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(InvalidMeasurement):
            client.capture_identity()


def test_numeric_json_overflow_is_retained_raw_without_breaking_the_journal(tmp_path):
    raw = fixture("generate-nonstream-response.json").rstrip()
    raw = raw[:-1] + b',"diagnostic":1e309}'
    path = tmp_path / "overflow.jsonl"
    client, _, _ = collector([raw], journal=JsonlJournal(path))
    with client:
        result = client.generate("synthetic", "SYNTHETIC prompt")
    assert result.exit_code == 2 and result.error == "invalid_json"
    assert json.loads(path.read_text())["raw_response_b64"]


def test_failed_api_residency_capture_retains_raw_body_and_cli_stderr(tmp_path):
    # Malformed API JSON still needs durable raw evidence, not an assumed match.
    journal = JsonlJournal(tmp_path / "metadata.jsonl")
    with OllamaCollector(
        PerfContract.windows(),
        journal=journal,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b'{"models":')),
    ) as client:
        result = client.capture_residency()
    assert result.exit_code == 2 and result.api_raw == b'{"models":'


def test_cli_stderr_and_status_are_retained_on_failure():
    def run(argv, *, timeout):
        return subprocess.CompletedProcess(argv, 9, "FAKE partial text", "FAKE stderr")

    with OllamaCollector(
        PerfContract.windows(),
        runner=run,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=fixture("api-ps-loaded.json"))),
    ) as client:
        result = client.capture_residency()
    assert result.cli_stderr == "FAKE stderr" and result.cli_exit_code == 9


def test_default_request_clock_is_perf_counter():
    import inspect
    import time

    assert inspect.signature(OllamaCollector).parameters["clock"].default is time.perf_counter


def test_nonstream_is_diagnostic_only_and_never_silently_substitutes_for_registered_streaming():
    client, requests, _ = collector([fixture("generate-nonstream-response.json")])
    with client:
        result = client.generate("a1-p01", "SYNTHETIC prompt", stream=False)
    assert result.error == "unsupported_protocol" and result.exit_code == 2 and not requests


def test_other_residency_representation_is_never_compared_to_text_source():
    from ledger.perf_contract import Residency

    contract = replace(PerfContract.windows(), expected_residency=Residency("api/ps/v1:1", "api/ps/v1:2"))
    with OllamaCollector(
        contract, transport=httpx.MockTransport(lambda r: pytest.fail("must fail before HTTP"))
    ) as client:
        result = client.capture_residency()
    assert result.error == "residency_representation_changed" and result.exit_code == 2
