"""Exploratory P0 v2 diagnostics: aggregates only. Never prints rationale text or a single score.

    probe/.venv/Scripts/python.exe probe/analysis/paraphrase_diagnostics.py

Reads probe/results/calls.jsonl and probe/data/turns.jsonl (read-only). Prints, per judge / scorer /
turn subset (all, synthetic, owner-usage):
- the mean score per prompt variant (canonical = condition A; para1..para3 = condition B);
- for condition-A groups (judge, turn, scorer; 10 runs each): how many groups have all-identical
  rationales and how many have all-identical scores (counts only; the text is compared, never shown);
- the local judge's mean per-turn sigma_A / pooled sigma_B restricted to the synthetic turns, computed
  with the frozen probe's own functions.
It does not change any verdict: the pre-registered report (probe/results/report.md) is final.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

PROBE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROBE))

import ledger_judge_probe as p  # noqa: E402 - the frozen probe module, imported read-only

VARIANTS = ("canonical", *p.PARAPHRASES)


def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 3) if xs else None


def main() -> int:
    paths = p.Paths(PROBE)
    loaded = p.load_all(paths)
    source = {t["id"]: t["source"] for t in loaded["turns"]}
    rows = [json.loads(x) for x in paths.calls.read_text(encoding="utf-8").splitlines() if x.strip()]
    ok = [r for r in rows if r.get("status") == "ok"]
    subsets = {"all": None, "synthetic": "synthetic", "owner-usage": "owner-usage"}
    out: dict = {"rows": len(rows), "ok": len(ok), "variant_means": {}, "condition_A_groups": {}}

    for judge in sorted({r["judge"] for r in ok}):
        for scorer in p.SCORERS:
            for name, src in subsets.items():
                sel = [r for r in ok if r["judge"] == judge and r["scorer"] == scorer
                       and (src is None or source[r["turn_id"]] == src)]  # fmt: skip
                if not sel:
                    continue
                means = {v: _mean([r["score"] for r in sel if r["paraphrase"] == v]) for v in VARIANTS}
                para = [means[v] for v in p.PARAPHRASES if means[v] is not None]
                means["max_paraphrase_gap"] = round(max(para) - min(para), 3) if para else None
                means["turns"] = len({r["turn_id"] for r in sel})
                out["variant_means"][f"{judge}/{scorer}/{name}"] = means

    groups: dict = defaultdict(list)
    for r in ok:
        if r["condition"] == "A":
            groups[(r["judge"], r["turn_id"], r["scorer"])].append(r)
    for judge in sorted({k[0] for k in groups}):
        for scorer in (*p.SCORERS, "all"):
            gs = [g for k, g in groups.items() if k[0] == judge and (scorer == "all" or k[2] == scorer)]
            out["condition_A_groups"][f"{judge}/{scorer}"] = {
                "groups": len(gs),
                "identical_rationale": sum(1 for g in gs if len({r["rationale"] for r in g}) == 1),
                "identical_score": sum(1 for g in gs if len({r["score"] for r in g}) == 1),
            }

    synth = [t["id"] for t in loaded["turns"] if t["source"] == "synthetic"]
    local = [r for r in rows if r.get("judge") == "local" and r.get("status") in p.COMPLETED]
    out["local_sigma_on_synthetic_turns"] = {"turns": len(synth)}
    for scorer in p.SCORERS:
        m = p.scorer_metrics(
            [r for r in local if r["scorer"] == scorer], synth, loaded["labels"], scorer, loaded["th"]
        )
        out["local_sigma_on_synthetic_turns"][scorer] = {
            "sigma_A_mean": round(m["sigma_A"]["mean"], 3),
            "sigma_B_pooled_mean": round(m["sigma_B_pooled"]["mean"], 3),
        }
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
