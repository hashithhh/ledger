"""L9 gross-control runner (owner-run, Run 8C): calibration pairs, detection rounds, aggregate.

    .venv\\Scripts\\python.exe scripts\\perf\\l9_gross.py calibrate --dose "num_gpu=24" --pair 1 ...
    .venv\\Scripts\\python.exe scripts\\perf\\l9_gross.py detect --round 1 ...
    .venv\\Scripts\\python.exe scripts\\perf\\l9_gross.py aggregate --l9-dir D --out l9-gross.json ...

Every subcommand needs --candidates (owner-approved), --binding, --l8-dir and --manifest.
The unbound sensitivity arm is NOT here: see l9_sensitivity.py.
"""

import sys
from pathlib import Path

# The hash-bound checkout, never another installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ledger.perf_runners import main_l9_gross, run_script  # noqa: E402

if __name__ == "__main__":
    run_script(main_l9_gross, __file__)
