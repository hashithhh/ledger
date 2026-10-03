"""Blind labelling CLI for L3 (owner tool). It reads a turns file and writes a labels file.

    python -m ledger.labelling --turns TURNS.jsonl --labels LABELS.jsonl [--seed N] [--check PATH ...]
        [--search-root DIR] [--ledger-dsn-env NAME | --skip-ledger-check] [--allow-scorer-fields]

Blindness by construction (hardened in run 7):
- Only the question, retrieved context, answer and tool calls are shown. Everything else in a turn (its
  id, source, `_meta`, any other field) is hidden. The id is replaced by a stable opaque key derived from the
  seed; the key -> id mapping goes to LABELS.keys.jsonl. Do not open that file, or the labels file (it
  records ids), until labelling is done.
- A field whose name looks like scorer, label or case output (STRIP_KEYS: score, verdict, label, expected,
  regression_kind, judgement, rationale, ...; any depth, case and `_`/`-` ignored) is stripped from what is
  shown, including inside tool calls and context items; the tool prints how many turns were stripped (a count,
  never content). Such a field at the TOP level of a turn means the file looks like scorer output: refused,
  unless --allow-scorer-fields (then stripped too). Shown text that names a seeded regression kind or embeds a
  scorer-like JSON field is flagged by count.
- Scorer output is detected by CONTENT, whatever the file is called: every text file under the search root and
  each --check path is read, and any JSON row (or text line) that carries a scorer field and mentions one of
  these turns' ids refuses the run (ids are never printed). The search root is the turns file's GRANDPARENT
  directory (so probe/candidates/x.jsonl searches probe/, which holds the P0 and L1b results), or
  --search-root; a drive root or the home directory is refused, and the scan is bounded (MAX_FILES).
- Scores in Ledger's Postgres: the run is refused if Ledger has any score on a trace named by these turns
  (the id itself, a 64-hex turn id, or `nexus-<_meta.message_id>`, which is how the Nexus adapter names
  traces). The query is read-only. If the DSN env var is unset or the database is unreachable, the run is
  refused unless --skip-ledger-check is passed (the check is then reported as skipped).
- An empty turns file, or one where no turn has anything left to show, exits non-zero.
- Turns are shown in a seeded shuffled order; each label line records its position, the seed and the time. A
  restart reuses the recorded seed, so the order and the keys do not change mid-way.

Labels file: one JSON object per line, {"id", "task_completed", "grounded", "order", "seed",
"labelled_at_utc"}, append-only; a restart skips ids already labelled. Criteria follow the two fields
of probe/LABELING.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path

SHOWN = ("question", "retrieved_context", "answer", "tool_calls")
CRITERIA = ("task_completed", "grounded")


def _norm(key) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


# A turn carrying one of these at the top level looks like scorer / label / case output.
SCORER_KEYS = {_norm(k) for k in (
    "score", "scores", "rationale", "verdict", "judge", "judgement", "judgment", "low_confidence", "value",
    "task_completed", "grounded", "label", "labels", "expected", "expected_behaviour", "expected_behavior",
    "regression_kind")}  # fmt: skip
# Stripped from what is shown, at any depth (tool calls, context items, nested values).
STRIP_KEYS = {_norm(k) for k in (
    "score", "scores", "verdict", "verdicts", "label", "labels", "expected", "expected_behaviour",
    "expected_behavior", "expected_output", "regression", "regression_kind", "judgement", "judgment",
    "judgements", "judgments", "rationale", "low_confidence", "fault", "fault_kind", "injected", "injection",
    "task_completed", "grounded")}  # fmt: skip
# Rows of scorer output carry at least one of these (content-based detection).
SCORE_FIELDS = {_norm(k) for k in (
    "score", "scores", "verdict", "verdicts", "judgement", "judgment", "rationale",
    "low_confidence")}  # fmt: skip
SCORE_WORD_RE = re.compile(r"\b(scores?|verdicts?|judge?ments?|rationale)\b", re.IGNORECASE)
# Shown text that names a seeded fault kind, a fake-judge marker, or embeds a scorer-like JSON field.
FLAG_RE = re.compile(
    r"path_loop|prompt_change|tool_schema_break|retrieval_degrade|hallucination|FAKE_SCORE|inject"
    r'|"(score|verdict|label|expected|regression_kind|judge?ment)"\s*:',
    re.IGNORECASE,
)
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
}
MAX_FILES = 20_000
MAX_FILE_BYTES = 50_000_000
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class Refused(Exception):
    """The tool will not start: labelling would not be blind."""


def _strip(value) -> tuple[object, int]:
    """Copy of `value` without STRIP_KEYS fields at any depth, and how many fields were removed."""
    if isinstance(value, dict):
        out, n = {}, 0
        for k, v in value.items():
            if _norm(k) in STRIP_KEYS:
                n += 1
                continue
            out[k], m = _strip(v)
            n += m
        return out, n
    if isinstance(value, list):
        out, n = [], 0
        for v in value:
            c, m = _strip(v)
            out.append(c)
            n += m
        return out, n
    return value, 0


def _strings(value) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def load_turns(path: Path, *, allow_scorer_fields: bool = False) -> tuple[list[dict], dict]:
    """Returns (turns, summary). Each turn: {"id", "shown", "lookups"}; summary holds counts only."""
    turns, stripped, flagged, rejected = [], 0, 0, 0
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise Refused(f"{path} line {n} is not a JSON object")
        leaked = sorted(k for k in row if _norm(k) in SCORER_KEYS)
        if leaked and not allow_scorer_fields:
            raise Refused(
                f"{path} line {n} carries scorer/label fields {leaked}; give me a turns-only file "
                "(or pass --allow-scorer-fields to strip them)"
            )
        if not isinstance(row.get("id"), str) or not row["id"]:
            raise Refused(f"{path} line {n} has no string id")
        shown, n_stripped = _strip({k: row.get(k) for k in SHOWN})
        stripped += bool(n_stripped or leaked)
        if not (shown.get("question") or shown.get("answer")):
            rejected += 1  # nothing a labeller could judge
            continue
        flagged += any(FLAG_RE.search(s) for s in _strings(shown))
        meta = row.get("_meta") if isinstance(row.get("_meta"), dict) else {}
        lookups = [row["id"]]
        if meta.get("message_id"):
            lookups.append(f"nexus-{meta['message_id']}")
        turns.append({"id": row["id"], "shown": shown, "lookups": lookups})
    if len({t["id"] for t in turns}) != len(turns):
        raise Refused(f"{path} has duplicate ids")
    if not turns:
        why = (
            f"all {rejected} turn(s) were rejected (no question or answer left to show)"
            if rejected
            else "it is empty"
        )
        raise Refused(f"{path} has no turn to label: {why}")
    return turns, {"turns": len(turns), "stripped": stripped, "flagged": flagged, "rejected": rejected}


def search_root(turns_path: Path, override: Path | None = None) -> Path:
    root = (override or turns_path.resolve().parent.parent).resolve()
    if root == Path(root.anchor) or root == Path.home().resolve():
        raise Refused(f"refusing to search {root} for scorer output (drive root or home); pass --search-root")
    return root


def _candidate_files(root: Path, extra: Iterable[Path]) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        found += [Path(dirpath) / f for f in filenames]
        if len(found) > MAX_FILES:
            raise Refused(f"more than {MAX_FILES} files under {root}; pass a narrower --search-root")
    for e in extra:
        found += [p for p in e.rglob("*") if p.is_file()] if e.is_dir() else [e]
    return sorted({p.resolve() for p in found})


def _has_score_field(obj) -> bool:
    if isinstance(obj, dict):
        return any(_norm(k) in SCORE_FIELDS for k in obj) or any(_has_score_field(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_score_field(v) for v in obj)
    return False


def _scored_mentions(text: str, ids: list[str]) -> int:
    """How many `ids` appear in a scorer-output row of `text` (a JSON document, JSON lines or plain text)."""
    present = [i for i in ids if i in text]
    if not present:
        return 0
    try:
        rows = [(json.loads(text), text)]
    except ValueError:
        rows = []
        for line in text.splitlines():
            try:
                rows.append((json.loads(line), line))
            except ValueError:
                rows.append((None, line))
    hit = set()
    for obj, raw in rows:
        scored = _has_score_field(obj) if obj is not None else bool(SCORE_WORD_RE.search(raw))
        if scored:
            hit.update(i for i in present if i in raw)
    return len(hit)


def refuse_if_scored(
    turns: list[dict], root: Path, extra: Iterable[Path] = (), skip: Iterable[Path] = ()
) -> None:
    ids = sorted({x for t in turns for x in t["lookups"]})
    skip = {p.resolve() for p in skip}
    for p in _candidate_files(root, extra):
        if p in skip:
            continue
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:8192]:
            continue  # binary
        hits = _scored_mentions(data.decode("utf-8", errors="ignore"), ids)
        if hits:
            raise Refused(
                f"scorer output for {hits} of these turns exists in {p}; label before any scorer runs"
            )


def ledger_scored_traces(dsn: str, turns: list[dict]) -> int:
    """Read-only: how many of these turns already have a score in Ledger (by trace id or turn id)."""
    import psycopg

    names = sorted({x for t in turns for x in t["lookups"]})
    hexes = sorted(x for x in names if HEX64.match(x))
    with psycopg.connect(dsn, connect_timeout=5, options="-c default_transaction_read_only=on") as conn:
        row = conn.execute(
            "SELECT count(DISTINCT t.trace_id) FROM scores s JOIN turns t ON t.turn_id = s.turn_id "
            "WHERE t.trace_id = ANY(%s) OR t.turn_id = ANY(%s)",
            (names, hexes),
        ).fetchone()
    return row[0]


def _key(seed: int, turn_id: str) -> str:
    return "k" + hashlib.sha256(f"{seed}\x00{turn_id}".encode()).hexdigest()[:10]


def _write_keys(keys_path: Path, keys: dict[str, str]) -> None:
    """key -> id mapping, append-only; refuses if an earlier session recorded a different mapping."""
    known = {}
    if keys_path.exists():
        for x in keys_path.read_text(encoding="utf-8").splitlines():
            if x.strip():
                rec = json.loads(x)
                known[rec["key"]] = rec["id"]
    clash = [k for k, i in keys.items() if k in known and known[k] != i]
    if clash or len(set(keys.values())) != len(keys):
        raise Refused(f"{keys_path} does not match these turns; move it aside or use the recorded seed")
    with keys_path.open("a", encoding="utf-8", newline="\n") as f:
        for k, i in keys.items():
            if k not in known:
                f.write(json.dumps({"key": k, "id": i}) + "\n")


def _render(turn: dict, key: str, position: int, total: int) -> str:
    s = turn["shown"]
    lines = [f"=== turn {position}/{total}  key={key}", "", "QUESTION:", str(s.get("question") or "")]
    ctx = s.get("retrieved_context") or []
    lines += ["", f"RETRIEVED CONTEXT ({len(ctx)} chunk(s)):"]
    lines += [f"  [{i}] {c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)}"
              for i, c in enumerate(ctx, 1)] or ["  (none)"]  # fmt: skip
    lines += ["", "ANSWER:", str(s.get("answer") or "")]
    calls = s.get("tool_calls") or []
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


def keys_path_for(labels_path: Path) -> Path:
    return labels_path.with_name(labels_path.name + ".keys.jsonl")


def label(turns_path: Path, labels_path: Path, *, seed: int | None, check: Iterable[Path] = (),
          ask: Callable[[str], str] = input, out=sys.stdout, root: Path | None = None,
          ledger_check: Callable[[list[dict]], int] | None = None,
          allow_scorer_fields: bool = False) -> tuple[int, int]:  # fmt: skip
    """Returns (labels written this session, seed used). `ledger_check(turns)` returns how many turns already
    have scores in Ledger; main() always supplies it unless --skip-ledger-check."""
    turns, summary = load_turns(turns_path, allow_scorer_fields=allow_scorer_fields)
    keys_path = keys_path_for(labels_path)
    refuse_if_scored(turns, search_root(turns_path, root), check, skip=(turns_path, labels_path, keys_path))
    if ledger_check is not None:
        scored = ledger_check(turns)
        if scored:
            raise Refused(
                f"Ledger's database already has scores for {scored} of these turns; label before scoring"
            )
    existing = _existing(labels_path)
    if seed is None:
        seed = existing[0]["seed"] if existing else random.SystemRandom().randrange(2**31)
    keys = {_key(seed, t["id"]): t["id"] for t in turns}
    _write_keys(keys_path, keys)
    key_of = {i: k for k, i in keys.items()}
    print(f"{summary['turns']} turn(s) to label; "
          f"scorer/label-like fields stripped from {summary['stripped']}; "
          f"flagged {summary['flagged']} (text names a fault kind or embeds a scorer field); "
          f"rejected {summary['rejected']} (nothing to show).", file=out)  # fmt: skip
    done = {x["id"] for x in existing}
    order = list(turns)
    random.Random(seed).shuffle(order)  # noqa: S311 - presentation order, not security
    written = 0
    for pos, turn in enumerate(order, 1):
        if turn["id"] in done:
            continue
        print(_render(turn, key_of[turn["id"]], pos, len(order)), file=out)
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
    p.add_argument("--search-root", type=Path, default=None, help="default: the turns file's grandparent dir")
    p.add_argument(
        "--seed", type=int, default=None, help="shuffle seed (default: the recorded one, else random)"
    )
    p.add_argument(
        "--ledger-dsn-env",
        default="LEDGER_DATABASE_URL",
        help="env var holding a read-only DSN of Ledger's database (checked for existing scores)",
    )
    p.add_argument(
        "--skip-ledger-check",
        action="store_true",
        help="label without checking Ledger's database (only if these turns never went to Ledger)",
    )
    p.add_argument("--allow-scorer-fields", action="store_true",
                   help="strip top-level scorer/label fields instead of refusing the file")  # fmt: skip
    args = p.parse_args(argv)
    try:
        if args.skip_ledger_check:
            print("NOTE: Ledger's database was NOT checked for existing scores (--skip-ledger-check).")
            ledger_check = None
        else:
            dsn = os.environ.get(args.ledger_dsn_env)
            if not dsn:
                raise Refused(
                    f"{args.ledger_dsn_env} is not set, so Ledger's database cannot be checked for existing "
                    "scores; set it to a read-only DSN, or pass --skip-ledger-check"
                )

            def ledger_check(turns: list[dict]) -> int:
                try:
                    return ledger_scored_traces(dsn, turns)
                except Exception as e:  # noqa: BLE001 - any failure to check means "not checked"
                    raise Refused(
                        f"Ledger's database is unreachable ({type(e).__name__}), so it cannot be checked for "
                        "existing scores; fix the DSN, or pass --skip-ledger-check"
                    ) from e

        n, seed = label(args.turns, args.labels, seed=args.seed, check=args.check, root=args.search_root,
                        ledger_check=ledger_check, allow_scorer_fields=args.allow_scorer_fields)  # fmt: skip
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    print(f"{n} label(s) written to {args.labels} (seed {seed}); key map: {keys_path_for(args.labels)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
