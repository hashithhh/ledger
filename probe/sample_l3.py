"""Seeded P5 sample of unseen candidate IDs from before the recorded L2 start."""

import argparse
import json
import random
from datetime import datetime
from pathlib import Path


def timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("an explicit time zone is required")
    return stamp


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]


def sample(candidates, exclusions, before, out):
    seen = {r["id"] for path in exclusions for r in rows(path)}
    exported = rows(candidates)
    pool = [r for r in exported if r["id"] not in seen and timestamp(r["_meta"]["created_at"]) < before]
    random.Random(20261004).shuffle(pool)  # noqa: S311 - reproducible sample
    picked = pool[:80]
    if not picked:
        raise ValueError("no eligible turns before the L2 start")
    with out.open("x", encoding="utf-8") as stream:
        for row in picked:
            stream.write(json.dumps(row) + "\n")
    print(f"exported {len(exported)}, eligible {len(pool)}, picked {len(picked)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", required=True, type=timestamp, help="recorded UTC L2 start")
    p.add_argument("--candidates", type=Path, default=Path("probe/candidates/nexus_turns.jsonl"))
    p.add_argument(
        "--exclude",
        type=Path,
        nargs="+",
        default=[Path("probe/data/turns.jsonl"), Path("probe/v3/data/turns.jsonl")],
    )
    p.add_argument("--out", type=Path, default=Path("probe/candidates/l3_turns.jsonl"))
    args = p.parse_args()
    sample(args.candidates, args.exclude, args.before, args.out)
