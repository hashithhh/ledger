"""Score frozen blind labels with the canonical local scorers and report L3 agreement."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import NormalDist

import numpy as np
import yaml
from ledger_judge_probe import bootstrap_ci, cohen_kappa, spearman

from ledger.scorers.base import TurnView
from ledger.scorers.decomposed import DecomposedTaskCompletionScorer
from ledger.scorers.judge import JudgeClient, JudgeConfig, JudgeError
from ledger.scorers.llm import GroundednessScorer

ROOT = Path(__file__).resolve().parent


def agreement(scores, gold, seed):
    values = np.asarray(scores)
    labels = np.asarray(gold, dtype=int)
    passes = values >= 0.5
    n = len(values)
    rho = spearman(values, labels) if n >= 2 else math.nan
    fisher = None
    if n > 3 and math.isfinite(rho):
        if abs(rho) >= 1 - 1e-15:
            fisher = [math.copysign(1, rho)] * 2
        else:
            delta = NormalDist().inv_cdf(0.975) / math.sqrt(n - 3)
            z = math.atanh(rho)
            fisher = [math.tanh(z - delta), math.tanh(z + delta)]
    boot = dict(resamples=10000, seed=seed, ci=0.95)
    kappa = cohen_kappa(passes, labels) if n else math.nan
    table = [[int(np.sum((labels == g) & (passes == p))) for p in (0, 1)] for g in (0, 1)]
    return {
        "n": n,
        "rho": rho,
        "rho_fisher_95": fisher,
        "kappa": kappa,
        "rho_bootstrap_95": bootstrap_ci(spearman, [values, labels], **boot),
        "kappa_bootstrap_95": bootstrap_ci(cohen_kappa, [passes, labels], **boot),
        "table_actual_rows_predicted_columns_fail_pass": table,
        "raw_agreement": float(np.mean(passes == labels)) if n else None,
        "label_pass_rate": float(labels.mean()) if n else None,
        "scorer_pass_rate": float(passes.mean()) if n else None,
    }


def by_id(raw):
    rows = {}
    for line in raw.splitlines():
        if line.strip():
            row = json.loads(line)
            key = row["id"]
            if not isinstance(key, str) or not key or key in rows:
                raise ValueError("missing or duplicate turn id")
            rows[key] = row
    return rows


def json_safe(data):
    if isinstance(data, dict):
        return {key: json_safe(value) for key, value in data.items()}
    if isinstance(data, float) and not math.isfinite(data):
        return None
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", required=True, type=Path)
    parser.add_argument("--labels", required=True, type=Path)
    parser.add_argument("--labels-sha256", required=True, help="digest committed before scoring")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, required=True, help="predeclared bootstrap seed")
    parser.add_argument("--fixture-url", help="fixture judge; accepts only the bundled FAKE inputs")
    args = parser.parse_args(argv)
    if args.fixture_url:
        fixtures = ROOT / "tests" / "fixtures"
        for path, name in ((args.turns, "FAKE_turns.jsonl"), (args.labels, "FAKE_labels.jsonl")):
            if path.resolve() != fixtures / name:
                parser.error("fixture mode requires the bundled FAKE files")
    label_bytes = args.labels.read_bytes()
    if hashlib.sha256(label_bytes).hexdigest() != args.labels_sha256:
        parser.error("label digest differs from the supplied freeze")
    labels = by_id(label_bytes)
    turn_bytes = args.turns.read_bytes()
    turns = by_id(turn_bytes)
    if not labels or labels.keys() - turns.keys():
        parser.error("every label needs a matching turn")
    for label in labels.values():
        if any(type(label.get(field)) is not bool for field in ("task_completed", "grounded")):
            parser.error("both labels must be booleans")
    minority = min(sum(row["task_completed"] == v for row in labels.values()) for v in (False, True))
    if not args.fixture_url and (len(labels) < 50 or minority < 10):
        parser.error("need 50 labelled turns and 10 minority task-completion labels before scoring")

    cfg = yaml.safe_load((ROOT / "v3/config.yaml").read_bytes())
    local = next(j for j in cfg["judges"] if j["name"] == "local")
    judge = JudgeClient(
        JudgeConfig(
            base_url=args.fixture_url or local["base_url"],
            model=local["model"],
            temperature=cfg["shipping_temperature"],
            extra_body=local["extra_body"],
            max_tokens=cfg["max_tokens"],
            timeout_s=cfg["timeout_s"],
        )
    )
    try:
        with args.out.open("x", encoding="utf-8") as out:

            def record(row):
                out.write(json.dumps(json_safe(row), allow_nan=False) + "\n")
                out.flush()

            record(
                {
                    "fixture": bool(args.fixture_url),
                    "labels_sha256": args.labels_sha256,
                    "turns_sha256": hashlib.sha256(turn_bytes).hexdigest(),
                    "seed": args.seed,
                    "labelled": len(labels),
                    "bootstrap_resamples": 10000,
                    "threshold": 0.5,
                    "temperature": judge.config.temperature,
                    "runs_per_turn": 1,
                }
            )
            for scorer, field in (
                (DecomposedTaskCompletionScorer(judge), "task_completed"),
                (GroundednessScorer(judge), "grounded"),
            ):
                scores, gold, failures = [], [], []
                for key, label in labels.items():
                    t = turns[key]
                    view = TurnView(
                        turn_id=key,
                        project_id=0,
                        content_stored=True,
                        input=t["question"],
                        output=t["answer"],
                        retrieved_context=t["retrieved_context"],
                        tool_calls=t["tool_calls"],
                        tool_calls_meta=[],
                        tools_declared=[],
                        agent_model=None,
                        expected_min_steps=None,
                        metadata={},
                    )
                    try:
                        result = scorer.score(view)
                    except JudgeError as exc:
                        if not str(exc).startswith("judge output failed strict parse twice:"):
                            raise
                        failures.append(key)
                        record({"scorer": scorer.name, "id": key, "parse_failure": True})
                    else:
                        scores.append(result.value)
                        gold.append(label[field])
                        record(
                            {
                                "scorer": scorer.name,
                                "id": key,
                                "value": result.value,
                                "parse_attempts": result.details["parse_attempts"],
                            }
                        )
                record(
                    {
                        "scorer": scorer.name,
                        "version": scorer.version,
                        "parse_failures": failures,
                        "agreement": agreement(scores, gold, args.seed),
                    }
                )
            record({"complete": True})
    finally:
        judge.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
