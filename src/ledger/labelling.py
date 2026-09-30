"""Blind labelling CLI for L3 (owner tool). It reads ONLY a turns file and writes a labels file.

    python -m ledger.labelling --turns TURNS.jsonl --labels LABELS.jsonl [--check PATH ...] [--seed N]

Blindness by construction:
- Each turn is reduced to an allow-list of fields (id, question, retrieved_context, answer, tool_calls)
  before anything is shown. Nothing else in the turns file is ever displayed.
- It refuses to start if the turns file carries any scorer-like field (score, rationale, verdict, ...),
  or if any scorer output mentioning one of these turn ids exists: every `calls.jsonl`, `report.json`,
  `report.md` and `*score*` file under the turns file's parent directory, plus each `--check` path, is
  searched for the ids (they are never printed).
- Turns are shown in a seeded shuffled order; each label line records its position, the seed and the
  time. A restart reuses the recorded seed, so the order does not change mid-way.

Labels file: one JSON object per line, {"id", "task_completed", "grounded", "order", "seed",
"labelled_at_utc"}, append-only; a restart skips ids already labelled. Criteria follow the two fields
of probe/LABELING.md.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path

SHOWN = ("id", "question", "retrieved_context", "answer", "tool_calls")
CRITERIA = ("task_completed", "grounded")
SCORER_KEYS = {"score", "scores", "rationale", "verdict", "judge", "judgement", "low_confidence", "value",
               "task_completed", "grounded", "label", "labels"}  # fmt: skip
OUTPUT_NAMES = ("calls.jsonl", "report.json", "report.md")


class Refused(Exception):
    """The tool will not start: labelling would not be blind."""


def load_turns(path: Path) -> list[dict]:
    turns = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        leaked = sorted(SCORER_KEYS & set(row))
        if leaked:
            raise Refused(f"{path} line {n} carries scorer/label fields {leaked}; give me a turns-only file")
        if not isinstance(row.get("id"), str) or not row["id"]:
            raise Refused(f"{path} line {n} has no string id")
        turns.append({k: row.get(k) for k in SHOWN})
    if len({t["id"] for t in turns}) != len(turns):
        raise Refused(f"{path} has duplicate ids")
    return turns


def _candidate_outputs(turns_path: Path, extra: Iterable[Path]) -> list[Path]:
    root = turns_path.resolve().parent.parent
    found = [
        p for p in root.rglob("*") if p.is_file() and (p.name in OUTPUT_NAMES or "score" in p.name.lower())
    ]
    for e in extra:
        found += [p for p in e.rglob("*") if p.is_file()] if e.is_dir() else [e]
    return sorted(set(found))


def refuse_if_scored(turns: list[dict], turns_path: Path, extra: Iterable[Path] = ()) -> None:
    ids = [t["id"] for t in turns]
    for p in _candidate_outputs(turns_path, extra):
        if p.resolve() == turns_path.resolve():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        hits = sum(1 for i in ids if i in text)
        if hits:
            raise Refused(
                f"scorer output for {hits} of these turns exists in {p}; label before any scorer runs"
            )


def _render(turn: dict, position: int, total: int) -> str:
    lines = [
        f"=== turn {position}/{total}  id={turn['id']}",
        "",
        "QUESTION:",
        str(turn.get("question") or ""),
    ]
    ctx = turn.get("retrieved_context") or []
    lines += ["", f"RETRIEVED CONTEXT ({len(ctx)} chunk(s)):"]
    lines += [f"  [{i}] {c}" for i, c in enumerate(ctx, 1)] or ["  (none)"]
    lines += ["", "ANSWER:", str(turn.get("answer") or "")]
    calls = turn.get("tool_calls") or []
    lines += ["", f"TOOL CALLS ({len(calls)}):"]
    lines += [f"  {json.dumps(c, ensure_ascii=False)}" for c in calls] or ["  (none)"]
    return "\n".join(lines)


def _ask(prompt: str, ask: Callable[[str], str]) -> bool | None:
    while True:
        a = ask(prompt).strip().lower()
        if a in ("y", "p", "pass"):
            return True
        if a in ("n", "f", "fail"):
            return False
        if a == "q":
            return None


def _existing(labels_path: Path) -> list[dict]:
    if not labels_path.exists():
        return []
    return [json.loads(x) for x in labels_path.read_text(encoding="utf-8").splitlines() if x.strip()]


def label(turns_path: Path, labels_path: Path, *, seed: int | None, check: Iterable[Path] = (),
          ask: Callable[[str], str] = input, out=sys.stdout) -> tuple[int, int]:  # fmt: skip
    """Returns (labels written this session, seed used)."""
    turns = load_turns(turns_path)
    refuse_if_scored(turns, turns_path, check)
    existing = _existing(labels_path)
    if seed is None:
        seed = existing[0]["seed"] if existing else random.SystemRandom().randrange(2**31)
    done = {x["id"] for x in existing}
    order = list(turns)
    random.Random(seed).shuffle(order)  # noqa: S311 - presentation order, not security
    written = 0
    for pos, turn in enumerate(order, 1):
        if turn["id"] in done:
            continue
        print(_render(turn, pos, len(order)), file=out)
        answers = {}
        for crit in CRITERIA:
            v = _ask(f"{crit}? [y/n, q to stop] ", ask)
            if v is None:
                return written, seed
            answers[crit] = v
        rec = {"id": turn["id"], **answers, "order": pos, "seed": seed,
               "labelled_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}  # fmt: skip
        with labels_path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec) + "\n")
        written += 1
    return written, seed


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.labelling", allow_abbrev=False)
    p.add_argument("--turns", required=True, type=Path)
    p.add_argument("--labels", required=True, type=Path)
    p.add_argument(
        "--check", action="append", default=[], type=Path, help="extra file/dir to search for scorer output"
    )
    p.add_argument(
        "--seed", type=int, default=None, help="shuffle seed (default: the recorded one, else random)"
    )
    args = p.parse_args(argv)
    try:
        n, seed = label(args.turns, args.labels, seed=args.seed, check=args.check)
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    print(f"{n} label(s) written to {args.labels} (seed {seed})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
