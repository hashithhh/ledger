"""L4c: embedding-similarity dedup challenger (pre-registered in docs/results/l4b-preregistration.md §6).

    python -m ledger.bench.l4c tune        # train split only -> tau
    python -m ledger.bench.l4c evaluate    # test split, ONCE (refuses if a result exists)

Reads the L4b pair-set files (label-free `features` + `root`). Embeds, per case,
`scorer + "\n" + tool sequence (structural-v1 buckets) + "\n" + answer` with a local Ollama embedding model
(localhost only). Predicted duplicate iff same scorer and cosine >= tau.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import sys
from itertools import combinations

import httpx

from ledger.bench.l4b import RESULTS, load_pair_set, verdict_for
from ledger.bench.l4b_signatures import _v1_parts

OLLAMA = "http://localhost:11434"
MODEL = "nomic-embed-text"
TAUS = [round(0.50 + i / 100, 2) for i in range(50)]  # 0.50 .. 0.99


def text_of(case: dict) -> str:
    f = case["features"]
    tools = " ".join(_v1_parts(f)["tools"])
    return f"{case['scorer']}\n{tools}\n{f.get('answer') or ''}"


def embed(texts: list[str]) -> list[list[float]]:
    r = httpx.post(f"{OLLAMA}/api/embed", json={"model": MODEL, "input": texts}, timeout=300)
    r.raise_for_status()
    return r.json()["embeddings"]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def pairs(cases: list[dict]) -> list[tuple[bool, bool, float]]:
    """(same scorer, true duplicate, cosine) for every pair."""
    vecs = embed([text_of(c) for c in cases])
    out = []
    for (a, va), (b, vb) in combinations(list(zip(cases, vecs, strict=True)), 2):
        same = a["scorer"] == b["scorer"]
        out.append((same, same and a["root"] == b["root"], cosine(va, vb) if same else -1.0))
    return out


def metrics_at(ps: list[tuple[bool, bool, float]], tau: float) -> dict:
    tp = fp = fn = tn = 0
    for same, true, cos in ps:
        pred = same and cos >= tau
        if true and pred:
            tp += 1
        elif pred:
            fp += 1
        elif true:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return {
        "pairs": len(ps),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
    }


def _f1(m: dict) -> float:
    p, r = m["precision"], m["recall"]
    return 2 * p * r / (p + r) if p and r else 0.0


def model_info() -> dict:
    tags = httpx.get(f"{OLLAMA}/api/tags", timeout=30).json().get("models", [])
    m = next((t for t in tags if t.get("name", "").startswith(MODEL)), {})
    return {"name": m.get("name"), "digest": m.get("digest"), "size_bytes_reported_by_ollama": m.get("size")}


def tune() -> dict:
    ps = pairs(load_pair_set("train"))
    grid = [{"tau": t, **metrics_at(ps, t)} for t in TAUS]
    best = None
    for g in grid:  # ties -> the higher tau (pre-registered), so >= while walking upwards
        if best is None or _f1(g) >= _f1(best):
            best = g
    out = {"split": "train", "model": model_info(), "chosen_tau": best["tau"], "chosen": best, "grid": grid}
    (RESULTS / "l4c-tuning.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return out


def evaluate() -> dict:
    path = RESULTS / "l4c-test-result.json"
    if path.exists():
        raise SystemExit(f"{path} exists: the test split is run once")
    tau = json.loads((RESULTS / "l4c-tuning.json").read_text(encoding="utf-8"))["chosen_tau"]
    m = metrics_at(pairs(load_pair_set("test")), tau)
    host = {"platform": platform.platform(), "python": platform.python_version()}
    out = {"row": "L4c", "split": "test", "model": model_info(), "tau": tau, "test": m,
           "verdict": verdict_for(m), "host": host}  # fmt: skip
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.l4c", allow_abbrev=False)
    p.add_argument("cmd", choices=("tune", "evaluate"))
    args = p.parse_args(argv)
    out = tune() if args.cmd == "tune" else evaluate()
    print(json.dumps({k: v for k, v in out.items() if k != "grid"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
