"""Load test (vault 4.7): ingest throughput and latency percentiles, then scoring drain, hardware named.

    python -m ledger.bench.load --api-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY \\
        [--total 5000] [--concurrency 16] [--turns 3] [--drain-timeout 900] \\
        [--hardware "Docker Desktop: 16 CPUs, 7.4 GiB"] [--out docs/results/load-....json]

Client side, HTTP only (httpx), against a real deployment (the measured run: `docker compose up`, real
Postgres). Ingest: `total` SYNTHETIC traces of `turns` turns, `concurrency` client threads, no retries;
latency is per POST /v1/traces round trip. Scoring: GET /v1/stats is polled until nothing is queued or
running; jobs/s = jobs done since the start / (drain end - ingest start), so it includes the overlap
with ingestion. The scorers are whatever the deployment runs (programmatic ones need no judge).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def make_payload(label: str, i: int, turns: int) -> dict:
    return {
        "trace_id": f"{label}-{i}",
        "agent": "load-test",
        "metadata": {"source": "load-test", "dataset": "synthetic"},
        "turns": [
            {
                "turn_index": t,
                "input": f"SYNTHETIC load question {i}.{t}",
                "output": f"SYNTHETIC load answer {i}.{t}",
                "retrieved_context": [f"SYNTHETIC context {i}.{t}"],
                "tool_calls": [{"name": "search", "arguments": {"q": f"{i}.{t}"}, "duration_ms": 1.0}],
                "tools": [{"name": "search", "parameters": {"type": "object"}}],
                "expected_min_steps": 1,
            }
            for t in range(turns)
        ],
    }


def _host(note: str | None) -> dict:
    return {
        "platform": platform.platform(),
        "processor": platform.processor() or "unknown",
        "logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
        "note": note,
    }


def _stats(http: httpx.Client) -> dict:
    return http.get("/v1/stats").raise_for_status().json()


def run(
    api_url: str,
    key: str,
    total: int = 5000,
    concurrency: int = 16,
    turns: int = 3,
    label: str | None = None,
    drain_timeout: float = 900.0,
    hardware: str | None = None,
) -> dict:
    label = label or f"load-{int(time.time())}"
    headers = {"Authorization": f"Bearer {key}"}
    local = threading.local()

    def client() -> httpx.Client:
        if not hasattr(local, "http"):
            local.http = httpx.Client(base_url=api_url, headers=headers, timeout=60.0)
        return local.http

    payloads = [make_payload(label, i, turns) for i in range(total)]

    def post(payload: dict) -> tuple[int, float]:
        start = time.perf_counter()
        try:
            status = client().post("/v1/traces", json=payload).status_code
        except httpx.HTTPError:
            status = 0
        return status, (time.perf_counter() - start) * 1000

    with httpx.Client(base_url=api_url, headers=headers, timeout=30.0) as http:
        before = _stats(http)
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            results = list(pool.map(post, payloads))
        ingest_s = time.perf_counter() - started
        created = [ms for status, ms in results if status == 201]
        statuses: dict[str, int] = {}
        for status, _ in results:
            statuses[str(status)] = statuses.get(str(status), 0) + 1
        ingest = {
            "requests": total,
            "created": len(created),
            "rejected_429": statuses.get("429", 0),
            "errors": total - len(created) - statuses.get("429", 0),
            "statuses": statuses,
            "turns": len(created) * turns,
            "seconds": round(ingest_s, 3),
            "requests_per_s": round(len(created) / ingest_s, 1),
            "turns_per_s": round(len(created) * turns / ingest_s, 1),
            "latency_ms": {
                "p50": round(percentile(created, 50), 2),
                "p95": round(percentile(created, 95), 2),
                "p99": round(percentile(created, 99), 2),
                "max": round(max(created), 2),
            }
            if created
            else None,
        }
        if drain_timeout <= 0:
            scoring = {"status": f"skipped (drain_timeout={drain_timeout:g})"}
        else:
            deadline = time.perf_counter() + drain_timeout
            while True:
                now = _stats(http)
                backlog = now["jobs"]["queued"] + now["jobs"]["running"]
                if backlog == 0 or time.perf_counter() > deadline:
                    break
                time.sleep(1.0)
            drained_s = time.perf_counter() - started
            done = now["jobs"]["done"] - before["jobs"]["done"]
            scoring = {
                "status": "drained" if backlog == 0 else f"NOT drained within {drain_timeout:g} s",
                "jobs_done": done,
                "jobs_dead": now["jobs"]["dead"] - before["jobs"]["dead"],
                "backlog_left": backlog,
                "seconds_from_ingest_start": round(drained_s, 1),
                "jobs_per_s": round(done / drained_s, 1),
            }
    return {
        "measurement": "Load test: ingest throughput/latency and scoring drain",
        "api_url": api_url,
        "total": total,
        "concurrency": concurrency,
        "turns_per_trace": turns,
        "ingest": ingest,
        "scoring": scoring,
        "host": _host(hardware),
        "data": "SYNTHETIC traces",
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.load", allow_abbrev=False)
    p.add_argument("--api-url", required=True)
    p.add_argument("--api-key-env", required=True, help="NAME of the env var holding the key")
    p.add_argument("--total", type=int, default=5000)
    p.add_argument("--concurrency", type=int, default=16)
    p.add_argument("--turns", type=int, default=3)
    p.add_argument("--drain-timeout", type=float, default=900.0)
    p.add_argument("--hardware", default=None, help="what the harness cannot detect (e.g. Docker limits)")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    key = os.environ.get(args.api_key_env, "")
    if not key:
        print("error: the env var named by --api-key-env is empty", file=sys.stderr)
        return 2
    report = run(args.api_url, key, args.total, args.concurrency, args.turns, None, args.drain_timeout,
                 args.hardware)  # fmt: skip
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
