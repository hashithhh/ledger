"""Seeded P5 sample of unseen candidate IDs."""

import argparse
import json
import random
from pathlib import Path


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]


def sample(candidates, exclusions, out):
    seen = {r["id"] for path in exclusions for r in rows(path)}
    exported = rows(candidates)
    pool = [r for r in exported if r["id"] not in seen]
    random.Random(20261004).shuffle(pool)  # noqa: S311 - reproducible sample
    picked = pool[:80]
    if not picked:
        raise ValueError("no eligible turns")
    with out.open("x", encoding="utf-8") as stream:
        for row in picked:
            stream.write(json.dumps(row) + "\n")
    print(f"exported {len(exported)}, eligible {len(pool)}, picked {len(picked)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--candidates", type=Path, default=Path("probe/candidates/nexus_turns.jsonl"))
    p.add_argument(
        "--exclude",
        type=Path,
        nargs="+",
        default=[Path("probe/data/turns.jsonl"), Path("probe/v3/data/turns.jsonl")],
    )
    p.add_argument("--out", type=Path, default=Path("probe/candidates/l3_turns.jsonl"))
    args = p.parse_args()
    sample(args.candidates, args.exclude, args.out)
