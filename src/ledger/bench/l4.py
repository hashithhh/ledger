"""L4 dedup measurement: a labelled pair set from seeded ground truth; structural-signature baseline.

    python -m ledger.bench.l4 --admin-url postgresql://...@127.0.0.1:55432/postgres [--rate 0.25] [--out ...]

1. A throwaway database; one content-storing project (ADR-013 opt-in); a DETERMINISTIC reference judge.
2. For each of the seeded agent's five regression kinds, the SYNTHETIC helpdesk workload is run with
   that one kind injected into a deterministic `rate` fraction of questions, through the real pipeline:
   POST /v1/traces -> worker -> all four scorers -> case proposal (dedup off, signatures recorded).
3. Labels (not hand-made): two cases are TRUE duplicates iff the same regression kind was injected into
   both turns (metadata.agent.seeded) and the same scorer failed. A pair is a PREDICTED duplicate iff
   both cases have the same scorer and the same structural signature.
4. Precision and recall over all case pairs, overall and per scorer.

Embedding challenger: runs only if a local embedding model is available; otherwise NOT MEASURED.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from itertools import combinations
from pathlib import Path

import psycopg
from psycopg import sql

from ledger.bench.l7 import create_database
from ledger.bench.reference_judge import start_reference_judge
from ledger.examples.seeded_agent import REGRESSIONS, SeededAgent
from ledger.workload import load_workload, run_workload

ROOT = Path(__file__).resolve().parents[3]
WORKLOAD = ROOT / "workloads" / "synthetic-helpdesk.json"
EMBEDDING_STATUS = {
    "status": "NOT MEASURED",
    "reason": "no local embedding model: Ollama has only chat models (ledger-judge-qwen3-4b-8k, "
    "qwen3:4b-instruct-2507, qwen3:8b); pulling one needs network beyond package installs and judge "
    "endpoints, which this run does not use",
}


def pair_metrics(cases: list[dict]) -> dict:
    tp = fp = fn = tn = 0
    for a, b in combinations(cases, 2):
        true = a["scorer"] == b["scorer"] and a["root"] == b["root"]
        pred = a["scorer"] == b["scorer"] and a["signature"] == b["signature"]
        if true and pred:
            tp += 1
        elif pred:
            fp += 1
        elif true:
            fn += 1
        else:
            tn += 1
    return {
        "pairs": tp + fp + fn + tn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }


class _ApiClient:
    """The workload runner's client interface over an in-process FastAPI TestClient."""

    def __init__(self, test_client, key: str):
        self.tc, self.headers = test_client, {"Authorization": f"Bearer {key}"}

    def ingest(self, payload: dict):
        r = self.tc.post("/v1/traces", json=payload, headers=self.headers)
        if r.status_code != 201:
            raise RuntimeError(f"ingest failed: HTTP {r.status_code} {r.text[:200]}")
        return r.json(), r.headers.get("Idempotent-Replay") == "true"


def run(admin_url: str, rate: float = 0.25, keep_database: bool = True) -> dict:
    from fastapi.testclient import TestClient

    from ledger.api.app import create_app
    from ledger.auth import create_api_key
    from ledger.config import Settings
    from ledger.db import make_pool
    from ledger.scorers import SCORER_NAMES
    from ledger.scoring import build_handler
    from ledger.worker import run_once

    started = time.monotonic()
    workload = load_workload(WORKLOAD)
    judge = start_reference_judge({q["question"]: q["expected"] for q in workload.questions})
    name, db_url = create_database(admin_url)
    try:
        settings = Settings(
            database_url=db_url, scorers=SCORER_NAMES, judge_base_url=judge.url,
            judge_model="reference-judge", judge_temperature="0", cold_start_min_samples=0, dedup="off",
            max_pending_jobs=1_000_000,
        )  # fmt: skip
        with psycopg.connect(db_url, autocommit=True) as conn:
            pid = conn.execute(
                "INSERT INTO projects (name, store_content) VALUES ('l4', true) RETURNING id"
            ).fetchone()[0]
            key = create_api_key(conn, pid, "l4-harness")
        runs = []
        with TestClient(create_app(settings)) as tc:
            client = _ApiClient(tc, key)
            for kind in REGRESSIONS:
                runs.append(run_workload(workload, SeededAgent([kind], rate), client, run_label=f"l4-{kind}",
                                         agent_name="seeded-agent"))  # fmt: skip
        handler = build_handler(settings)
        with make_pool(settings) as pool:
            pool.wait()
            while run_once(pool, handler, "l4-worker", settings):
                pass
        with psycopg.connect(db_url) as conn:
            rows = conn.execute(
                "SELECT id, scorer, signature, snapshot->'metadata'->'agent'->'seeded' FROM cases ORDER BY id"
            ).fetchall()
            job_states = dict(conn.execute("SELECT state, count(*) FROM jobs GROUP BY state").fetchall())
    finally:
        judge.stop()
        if not keep_database:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))

    cases = [
        {"id": cid, "scorer": scorer, "root": "+".join(seeded) if seeded else "none", "signature": sig}
        for cid, scorer, sig, seeded in rows
    ]
    groups: dict[str, dict] = {}
    for c in cases:
        g = groups.setdefault(f"{c['root']} / {c['scorer']}", {"cases": 0, "signatures": set()})
        g["cases"] += 1
        g["signatures"].add(c["signature"])
    per_scorer = {
        s: pair_metrics([c for c in cases if c["scorer"] == s]) for s in sorted({c["scorer"] for c in cases})
    }
    structural = pair_metrics(cases)
    return {
        "measurement": "L4 dedup on a labelled pair set",
        "pair_set": {
            "source": "seeded-failure agent ground truth, SYNTHETIC helpdesk workload (not hand labels)",
            "label_rule": "true duplicate iff same injected regression kind and same failing scorer",
            "prediction_rule": "predicted duplicate iff same scorer and same structural-v1 signature",
            "regression_kinds": list(REGRESSIONS),
            "rate": rate,
        },
        "judge": "DETERMINISTIC reference judge (oracle on the synthetic answers) for task_completion and "
        "groundedness; programmatic scorers are the real ones",
        "cases_total": len(cases),
        "true_duplicate_pairs": structural["tp"] + structural["fn"],
        "structural": structural,
        "structural_per_scorer": per_scorer,
        "groups": {
            k: {"cases": v["cases"], "distinct_signatures": len(v["signatures"])}
            for k, v in sorted(groups.items())
        },
        "queue_after_structural_fold": len({(c["scorer"], c["signature"]) for c in cases}),
        "true_distinct_failures": len({(c["scorer"], c["root"]) for c in cases}),
        "embedding_challenger": EMBEDDING_STATUS,
        "workload_runs": runs,
        "job_states": job_states,
        "database": name if keep_database else None,
        "host": {"platform": platform.platform(), "python": platform.python_version()},
        "seconds": round(time.monotonic() - started, 1),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.l4", allow_abbrev=False)
    p.add_argument("--admin-url", required=True, help="a Postgres URL allowed to CREATE DATABASE")
    p.add_argument("--rate", type=float, default=0.25)
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    report = run(args.admin_url, args.rate)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
