"""L10 false-block runner (owner-run, Run 8C): four scheduled runs per session, then the 20-slot aggregate.

    python scripts\\perf\\l10.py run --session 1 --binding l8-binding.json --l8-dir D --manifest M
    python scripts\\perf\\l10.py aggregate --l10-dir D --out l10.json --binding B --l8-dir D --manifest M

B comes only from the L8 binding and its hash-listed run files; it is never an argument.
"""

import sys
from pathlib import Path

# The hash-bound checkout, never another installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ledger.perf_runners import main_l10, run_script  # noqa: E402

if __name__ == "__main__":
    run_script(main_l10, __file__)
