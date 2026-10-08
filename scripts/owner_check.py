"""Owner loop: run one OWNER-REWRITE module's frozen acceptance tests plus its review tests, with a summary.

    .venv/Scripts/python.exe scripts/owner_check.py identity
    (modules: identity | schema | ingest | queue | scorer_base | all)

Prints, per test: PASS/FAIL/ERROR/SKIP and what it pins (the test's docstring, or the `# Pins:` comment above
it, or its name). Exits 0 only if every selected test passed. DB-backed tests need LEDGER_TEST_DATABASE_URL
(e.g. postgresql://ledger:ledger-test@127.0.0.1:55432/ledger_test with `docker start ledger-test-pg`).
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULES = {
    # module: (source file, frozen acceptance tests, review tests added 2026-10-01)
    "identity": ("src/ledger/identity.py", ["tests/test_identity.py"], ["tests/test_review_identity.py"]),
    "schema": ("src/ledger/schema.py", ["tests/test_trace_schema.py"],
               ["tests/test_review_schema.py", "tests/test_review_schema_fixes.py"]),
    "ingest": ("src/ledger/api/ingest.py", ["tests/test_ingest.py"], ["tests/test_review_ingest.py"]),
    "queue": ("src/ledger/queue.py", ["tests/test_queue.py", "tests/test_queue_hardening.py"],
              ["tests/test_review_queue.py"]),
    "scorer_base": ("src/ledger/scorers/base.py", ["tests/test_scorer_interface.py"],
                    ["tests/test_review_scorer_base.py", "tests/test_review_scorer_base_fixes.py",
                     "tests/test_review_scorer_base_hardening.py", "tests/test_judge_retry_semantics.py"]),
}  # fmt: skip


def pins(path: Path) -> dict[str, str]:
    """test name -> what it pins: docstring first line, else the `# Pins:` comment block above it."""
    src = path.read_text(encoding="utf-8")
    lines = src.splitlines()
    out = {}
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            doc = ast.get_docstring(node)
            if doc:
                out[node.name] = doc.strip().splitlines()[0]
                continue
            first = min([d.lineno for d in node.decorator_list] + [node.lineno]) - 2
            comment = []
            while first >= 0 and lines[first].lstrip().startswith("#"):
                comment.insert(0, lines[first].lstrip("# ").strip())
                first -= 1
            text = " ".join(comment)
            out[node.name] = text.removeprefix("Pins:").strip() if text else node.name.replace("_", " ")
    return out


def run(module: str) -> int:
    source, frozen, review = MODULES[module]
    files = [f for f in frozen + review if (ROOT / f).exists()]
    missing = [f for f in frozen + review if not (ROOT / f).exists()]
    with tempfile.TemporaryDirectory() as tmp:
        junit = Path(tmp) / "junit.xml"
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}", *files]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)  # noqa: S603 - fixed argv
        # The XML is pytest's own report, written just now to a private temp dir: not untrusted input.
        cases = ET.parse(junit).getroot().iter("testcase") if junit.exists() else []  # noqa: S314
        results = []
        for case in cases:
            outcome = "PASS"
            for tag, label in (("failure", "FAIL"), ("error", "ERROR"), ("skipped", "SKIP")):
                if case.find(tag) is not None:
                    outcome = label
            results.append((case.get("file") or case.get("classname", ""), case.get("name", ""), outcome))
    descriptions = {}
    for f in files:
        descriptions.update({(f, k): v for k, v in pins(ROOT / f).items()})
    print(f"== {module}: {source}")
    for f in files:
        kind = "frozen" if f in frozen else "review"
        print(f"-- {f} ({kind})")
        stem = Path(f).stem
        for _, name, outcome in [r for r in results if stem in r[0].replace("/", ".").replace("\\", ".")]:
            base = name.split("[")[0]
            print(f"   {outcome:5} {name}  —  {descriptions.get((f, base), base)}")
    counts = {o: sum(1 for r in results if r[2] == o) for o in ("PASS", "FAIL", "ERROR", "SKIP")}
    print(f"   summary: {counts['PASS']} passed, {counts['FAIL']} failed, {counts['ERROR']} errors, "
          f"{counts['SKIP']} skipped" + (f"; missing files: {missing}" if missing else ""))  # fmt: skip
    if not results:
        print(proc.stdout[-2000:] + proc.stderr[-2000:])
    if not os.environ.get("LEDGER_TEST_DATABASE_URL"):
        print("   note: LEDGER_TEST_DATABASE_URL is not set; DB-backed tests may have errored or skipped")
    return 0 if results and counts["FAIL"] == counts["ERROR"] == 0 and proc.returncode == 0 else 1


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in (*MODULES, "all"):
        print(f"usage: owner_check.py {{{'|'.join(MODULES)}|all}}", file=sys.stderr)
        return 2
    selected = list(MODULES) if argv[0] == "all" else [argv[0]]
    worst = 0
    for m in selected:
        worst = max(worst, run(m))
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
