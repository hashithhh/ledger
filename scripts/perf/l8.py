"""L8 runner (owner-run, Run 8C): two independent runs per session, then the 10-run aggregate.

    python scripts\\perf\\l8.py run --session 1 --contract C --manifest M
    python scripts\\perf\\l8.py aggregate --l8-dir D --out l8-binding.json --contract C --manifest M

Prints its own SHA-256 and refuses to start unless every runner file matches the manifest.
"""

import sys
from pathlib import Path

# The hash-bound checkout, never another installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ledger.perf_runners import main_l8, run_script  # noqa: E402

if __name__ == "__main__":
    run_script(main_l8, __file__)
