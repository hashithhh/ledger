"""L9 unbound-sensitivity runner (owner-run, Run 8C); separate from the gross runner by design.

It reads only `kind: "sensitivity"` candidates. None is bound today, so it reports
INCOMPLETE (exit 2), as pre-registration §6 (L9-v2 sensitivity) predicts.

    .venv\\Scripts\\python.exe scripts\\perf\\l9_sensitivity.py calibrate --dose NAME --pair 1 ...
"""

import sys
from pathlib import Path

# The hash-bound checkout, never another installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ledger.perf_runners import main_l9_sensitivity, run_script  # noqa: E402

if __name__ == "__main__":
    run_script(main_l9_sensitivity, __file__)
