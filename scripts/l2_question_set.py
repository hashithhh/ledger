"""Build, check and verify the owner's frozen L2 question set (P0.2). It never writes questions.

    python scripts/l2_question_set.py build QUESTIONS.txt --name p02 --out workloads/p02.json
    python scripts/l2_question_set.py verify workloads/p02.json --commit <freeze-commit>

QUESTIONS.txt is plain UTF-8 text the owner writes: one question per line; blank lines and lines
starting with '#' are ignored. Line order gives the ids (q0001, q0002, ...), so the file must not be
reordered after the freeze. A question may not span lines.

`build` refuses (exit 1) when the set has fewer than 200 questions or any exact duplicate (after
lower-casing and collapsing whitespace and punctuation). It warns, without refusing, below the
runbook's 220 margin and for near-duplicates (word-set Jaccard >= 0.8), because paraphrase padding
would inflate L2 without adding coverage; whether to keep a flagged pair is the owner's call.

`verify` checks that the workload file in the working tree is byte-identical to the one in the
freeze commit and that it still validates, then prints its sha256 for the results row.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
import subprocess
import sys
from pathlib import Path

MIN_QUESTIONS = 200  # results ledger L2 target
MARGIN = 220  # docs/runbooks/L2-nexus-run.md: ask a margin, failed-only turns are skipped
NEAR_DUPLICATE = 0.8
MIN_CHARS, MAX_CHARS = 8, 2000
DATASET = "nexus-scripted-workload"
NAME = re.compile(r"^[A-Za-z0-9._:-]{1,40}$")


def parse(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def _norm(q: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", q.lower()).split())


def check(questions: list[str]) -> tuple[list[str], list[str]]:
    """Return (errors, warnings)."""
    errors, warnings = [], []
    if len(questions) < MIN_QUESTIONS:
        errors.append(f"{len(questions)} questions; L2 needs at least {MIN_QUESTIONS}")
    elif len(questions) < MARGIN:
        warnings.append(f"{len(questions)} questions; the runbook asks for a margin of {MARGIN}")
    for i, q in enumerate(questions, 1):
        if not MIN_CHARS <= len(q) <= MAX_CHARS:
            errors.append(f"q{i:04d}: length {len(q)} is outside {MIN_CHARS}..{MAX_CHARS} characters")
    seen: dict[str, int] = {}
    for i, q in enumerate(questions, 1):
        key = _norm(q)
        if key in seen:
            errors.append(f"q{i:04d} duplicates q{seen[key]:04d}")
        else:
            seen[key] = i
    words = [set(_norm(q).split()) for q in questions]
    for (i, a), (j, b) in itertools.combinations(enumerate(words, 1), 2):
        similar = a and b and len(a & b) / len(a | b) >= NEAR_DUPLICATE
        if similar and _norm(questions[i - 1]) != _norm(questions[j - 1]):
            warnings.append(f"q{i:04d} and q{j:04d} are near-duplicates (paraphrase padding?)")
    return errors, warnings


def build_workload(questions: list[str], name: str, source_sha256: str) -> dict:
    return {
        "name": name,
        "dataset": DATASET,
        "provenance": {"written_by": "owner", "source_sha256": source_sha256, "questions": len(questions)},
        "documents": [],  # the documents live in Nexus; the bridge never uploads or reads them
        "questions": [{"id": f"q{i:04d}", "question": q} for i, q in enumerate(questions, 1)],
    }


def dumps(workload: dict) -> bytes:
    return (json.dumps(workload, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def cmd_build(args) -> int:
    if not NAME.match(args.name):
        print(f"error: --name must match {NAME.pattern}", file=sys.stderr)
        return 2
    raw = Path(args.questions).read_bytes()
    questions = parse(raw.decode("utf-8"))
    errors, warnings = check(questions)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    if errors:
        return 1
    data = dumps(build_workload(questions, args.name, hashlib.sha256(raw).hexdigest()))
    out = Path(args.out)
    if out.exists() and out.read_bytes() != data and not args.force:
        print(f"error: {out} exists with different content (frozen?); pass --force only before the freeze",
              file=sys.stderr)  # fmt: skip
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(json.dumps({"out": str(out), "questions": len(questions), "warnings": len(warnings),
                      "sha256": hashlib.sha256(data).hexdigest()}))  # fmt: skip
    return 0


def cmd_verify(args) -> int:
    path = Path(args.workload)
    data = path.read_bytes()
    rel = path.resolve().relative_to(Path(_git("rev-parse", "--show-toplevel").strip()).resolve())
    try:
        frozen = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "show", f"{args.commit}:{rel.as_posix()}"],  # noqa: S607 - git from PATH, like the other scripts
            check=True,
            capture_output=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        print(f"error: {rel} is not in commit {args.commit}: {exc.stderr.decode().strip()}", file=sys.stderr)
        return 1
    if frozen != data:
        print(f"error: {rel} differs from the frozen copy in {args.commit}", file=sys.stderr)
        return 1
    try:
        workload = json.loads(data)
        rows = workload["questions"]
        questions = [q["question"] for q in rows]
        ids = [q["id"] for q in rows]
        errors, _ = check(questions)
        if len(set(ids)) != len(ids):
            errors.append("duplicate question id")
        if not all(isinstance(i, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,60}", i) for i in ids):
            errors.append("invalid question id")
        if not NAME.fullmatch(workload["name"]) or workload.get("dataset") != DATASET:
            errors.append("invalid workload name or dataset")
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"error: invalid frozen workload: {exc}", file=sys.stderr)
        return 1
    if errors:
        print(f"error: frozen set no longer validates: {errors}", file=sys.stderr)
        return 1
    print(json.dumps({"workload": str(rel), "commit": args.commit, "questions": len(questions),
                      "sha256": hashlib.sha256(data).hexdigest(), "frozen": True}))  # fmt: skip
    return 0


def _git(*argv: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", *argv],  # noqa: S607 - git from PATH, like the other scripts
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="l2_question_set.py", allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("questions")
    b.add_argument("--name", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--force", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("workload")
    v.add_argument("--commit", required=True)
    args = p.parse_args(argv)
    return cmd_build(args) if args.cmd == "build" else cmd_verify(args)


if __name__ == "__main__":
    sys.exit(main())
