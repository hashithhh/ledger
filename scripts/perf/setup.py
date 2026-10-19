"""Runner setup (owner-run): the L8 contract from owner pins, and the hash manifest.

    python scripts\\perf\\setup.py l8-contract --pins pins.json --out l8-contract.json
    python scripts\\perf\\setup.py manifest --experiment L8 --contract l8-contract.json --out m.json
    python scripts\\perf\\setup.py rehearse --out-root scratchpad\\rehearsals

Review every runner file before writing a manifest: the manifest pins their SHA-256 values.
"""

import sys
from pathlib import Path

# The hash-bound checkout, never another installed copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ledger.perf_runners import main_setup, run_script  # noqa: E402

if __name__ == "__main__":
    run_script(main_setup, __file__)
