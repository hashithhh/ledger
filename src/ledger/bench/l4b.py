"""L4b: dedup redesign on a NEW labelled pair set, pre-registered in docs/results/l4b-preregistration.md.

    python -m ledger.bench.l4b build --admin-url URL   # both splits, real pipeline -> pair-set files
    python -m ledger.bench.l4b tune                        # train split only -> chosen signature
    python -m ledger.bench.l4b evaluate                    # test split, ONCE (refuses if a result exists)

Same workload, seeded agent, reference judge and pipeline as L4 (ledger.bench.l4); what changes:
- a question split (`l4b-split-1`) so train and test share no question;
- the agent's `affected()` is salted per split (`l4b-train-1`, `l4b-test-1`; L4 used no salt);
- the pair-set files keep each case's label (`root`) apart from its label-free `features`
  (ledger.bench.l4b_signatures.features); tuning and evaluation read only `scorer`, `root`, `features`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from dataclasses import replace
from pathlib import Path

import psycopg

from ledger.bench.l4 import ROOT, WORKLOAD, _ApiClient, pair_metrics
from ledger.bench.l4b_signatures import candidates, features, sig_v1
from ledger.bench.l7 import create_database
from ledger.bench.reference_judge import start_reference_judge
from ledger.examples.seeded_agent import REGRESSIONS, SeededAgent
from ledger.workload import load_workload, run_workload

RESULTS = ROOT / "docs" / "results"
SPLIT_SALT = "l4b-split-1"
INJECT_SALT = {"train": "l4b-train-1", "test": "l4b-test-1"}
RATE = 0.25


def _fraction(text: str) -> float:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16) / 2**32


def split_of(question_id: str) -> str:
    return "train" if _fraction(f"{SPLIT_SALT}:{question_id}") < 0.5 else "test"


class SaltedSeededAgent(SeededAgent):
    """The seeded agent with a salted choice of affected questions (a new seed; faults are unchanged)."""

    def __init__(self, regressions, rate: float, salt: str):
        super().__init__(regressions, rate)
        self.salt = salt

    def affected(self, question_id: str) -> bool:
        return _fraction(f"{self.salt}:{question_id}") < self.rate


def pair_set_path(split: str) -> Path:
    return RESULTS / f"l4b-pairset-{split}.jsonl"


def build_split(admin_url: str, split: str) -> dict:
    from fastapi.testclient import TestClient

    from ledger.api.app import create_app
    from ledger.auth import create_api_key
    from ledger.config import Settings
    from ledger.db import make_pool
    from ledger.scorers import SCORER_NAMES
    from ledger.scoring import build_handler
    from ledger.worker import run_once

    started = time.monotonic()
    full = load_workload(WORKLOAD)
    workload = replace(full, questions=[q for q in full.questions if split_of(q["id"]) == split])
    judge = start_reference_judge({q["question"]: q["expected"] for q in full.questions})
    name, db_url = create_database(admin_url)
    try:
        settings = Settings(
            database_url=db_url, scorers=SCORER_NAMES, judge_base_url=judge.url,
            judge_model="reference-judge", judge_temperature="0", cold_start_min_samples=0, dedup="off",
            max_pending_jobs=1_000_000,
        )  # fmt: skip
        with psycopg.connect(db_url, autocommit=True) as conn:
            pid = conn.execute(
                "INSERT INTO projects (name, store_content) VALUES ('l4b', true) RETURNING id"
            ).fetchone()[0]
            key = create_api_key(conn, pid, "l4b-harness")
        runs = []
        with TestClient(create_app(settings)) as tc:
            client = _ApiClient(tc, key)
            for kind in REGRESSIONS:
                agent = SaltedSeededAgent([kind], RATE, INJECT_SALT[split])
                runs.append(run_workload(workload, agent, client, run_label=f"l4b-{split}-{kind}",
                                         agent_name="seeded-agent"))  # fmt: skip
        handler = build_handler(settings)
        with make_pool(settings) as pool:
            pool.wait()
            while run_once(pool, handler, f"l4b-{split}-worker", settings):
                pass
        with psycopg.connect(db_url) as conn:
            rows = conn.execute("SELECT id, scorer, snapshot FROM cases ORDER BY id").fetchall()
            job_states = dict(conn.execute("SELECT state, count(*) FROM jobs GROUP BY state").fetchall())
    finally:
        judge.stop()
    lines = []
    for cid, scorer, snap in rows:
        seeded = ((snap.get("metadata") or {}).get("agent") or {}).get("seeded") or []
        lines.append({"id": cid, "scorer": scorer, "root": "+".join(seeded) if seeded else "none",
                      "features": features(snap)})  # fmt: skip
    path = pair_set_path(split)
    path.write_text(
        "".join(json.dumps(x, sort_keys=True) + "\n" for x in lines), encoding="utf-8", newline="\n"
    )
    return {"split": split, "questions": len(workload.questions), "cases": len(lines), "database": name,
            "job_states": job_states, "workload_runs": runs, "seconds": round(time.monotonic() - started, 1),
            "file": str(path.relative_to(ROOT)).replace("\\", "/")}  # fmt: skip


def load_pair_set(split: str) -> list[dict]:
    return [json.loads(x) for x in pair_set_path(split).read_text(encoding="utf-8").splitlines() if x.strip()]


def metrics_for(cases: list[dict], sig) -> dict:
    return pair_metrics(
        [{"scorer": c["scorer"], "root": c["root"], "signature": sig(c["features"])} for c in cases]
    )


def f1(m: dict) -> float:
    p, r = m["precision"], m["recall"]
    return 2 * p * r / (p + r) if p and r else 0.0


def tune() -> dict:
    train = load_pair_set("train")
    best = None
    table = []
    for name, params, fn in candidates():
        m = metrics_for(train, fn)
        table.append({"signature": name, "params": params, "precision": m["precision"], "recall": m["recall"],
                      "f1": f1(m)})  # fmt: skip
        if best is None or f1(m) > best["f1"]:  # strict: ties keep the earlier (pre-registered order)
            best = table[-1]
    out = {"split": "train", "cases": len(train), "structural_v1_train": metrics_for(train, sig_v1),
           "chosen": best, "grid": table}  # fmt: skip
    (RESULTS / "l4b-tuning.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return out


def verdict_for(m: dict) -> str:
    p, r = m["precision"], m["recall"]
    if r is not None and r < 0.5:
        return "FAIL (degenerate: R < 50%)"
    if p is None or p < 0.70:
        return "KILL (P < 70%)"
    return "PASS" if p >= 0.90 else "AMBER (70% <= P < 90%)"


def evaluate() -> dict:
    result_path = RESULTS / "l4b-test-result.json"
    if result_path.exists():
        raise SystemExit(f"{result_path} exists: the test split is run once (pre-registration section 4)")
    chosen = json.loads((RESULTS / "l4b-tuning.json").read_text(encoding="utf-8"))["chosen"]
    fn = next(f for n, p, f in candidates() if n == chosen["signature"] and p == chosen["params"])
    test = load_pair_set("test")
    m = metrics_for(test, fn)
    per_scorer = {
        s: metrics_for([c for c in test if c["scorer"] == s], fn) for s in sorted({c["scorer"] for c in test})
    }
    out = {"row": "L4b", "split": "test", "cases": len(test), "chosen": chosen, "test": m,
           "per_scorer": per_scorer,
           "verdict": verdict_for(m), "structural_v1_test_baseline": metrics_for(test, sig_v1),
           "host": {"platform": platform.platform(), "python": platform.python_version()}}  # fmt: skip
    result_path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.l4b", allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--admin-url", required=True)
    sub.add_parser("tune")
    sub.add_parser("evaluate")
    args = p.parse_args(argv)
    if args.cmd == "build":
        out = {s: build_split(args.admin_url, s) for s in ("train", "test")}
        (RESULTS / "l4b-build.json").write_text(
            json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        print(
            json.dumps(
                {s: {k: v for k, v in o.items() if k != "workload_runs"} for s, o in out.items()}, indent=1
            )
        )
    elif args.cmd == "tune":
        out = tune()
        print(json.dumps({k: v for k, v in out.items() if k != "grid"}, indent=1))
    else:
        print(json.dumps(evaluate(), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
