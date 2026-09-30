"""Load test harness (vault 4.7): ingest throughput and latency p50/p95, scoring drain, hardware named.

Runs against a real API over HTTP (the measured run uses the docker compose stack, real Postgres).
This test only checks the harness on a small live run.
"""

import pytest
from conftest import _app, live_server, make_project

from ledger.bench import load


def test_percentiles_are_nearest_rank():
    values = list(range(1, 101))  # 1..100 ms
    assert load.percentile(values, 50) == 50 and load.percentile(values, 95) == 95
    assert load.percentile(values, 100) == 100 and load.percentile([7.0], 95) == 7.0
    with pytest.raises(ValueError):
        load.percentile([], 50)


def test_payloads_are_synthetic_and_valid():
    from ledger.schema import TracePayload

    payload = load.make_payload("load-x", 3, turns=3)
    TracePayload.model_validate(payload)
    assert payload["trace_id"] == "load-x-3" and len(payload["turns"]) == 3
    assert all(t["input"].startswith("SYNTHETIC") for t in payload["turns"])


def test_a_small_live_load_run_reports_throughput_latency_and_drain(db_url):
    _, key = make_project(db_url, "load", store_content=True, label="load")
    app = _app(db_url, scorers=("path_efficiency",), cold_start_min_samples=0)
    with live_server(app) as base_url:
        report = load.run(base_url, key, total=20, concurrency=4, turns=2, label="t", drain_timeout=0)
    ingest = report["ingest"]
    assert (ingest["requests"], ingest["created"], ingest["errors"]) == (20, 20, 0)
    assert ingest["turns"] == 40 and ingest["requests_per_s"] > 0 and ingest["turns_per_s"] > 0
    assert 0 < ingest["latency_ms"]["p50"] <= ingest["latency_ms"]["p95"] <= ingest["latency_ms"]["max"]
    assert report["scoring"]["status"] == "skipped (drain_timeout=0)"
    assert report["host"]["logical_cpus"] > 0 and report["host"]["platform"]
