# Amendment note: `/api/show` export pin ignores `modelfile` PARAMETER line order

Status: **PROPOSED** (agent-written, 2026-11-22). Not part of any registered
amendment until the owner reviews and commits it. It changes a runner file
hashed by the manifest (`src/ledger/perf_manifest.py:26-50`), so the v2 pins,
contract and manifest are superseded and the owner re-pins as v3 (below).

Abbreviations: `A5:N` = `docs/results/perf-gate-amendment-5-linux.md`;
`W` = the owner's gitignored `scratchpad/run9/`.

## 1. What failed

L8 session 1 attempt `W/l8-runs/L8-session1-20261122T110725541774Z`
(started 2026-11-22 16:37:25 IST, `rebooted: true`): both runs exit 2,
`infra ["model_export_changed"]`, reasons `[model_export_changed,
invalid_evidence]`. `observed_model_export_sha256` is `d75b8814...` in both
`run-1.json` and `run-2.json`; the v2 pin (`W/pins-v2.json`) is `323b2fce...`.
The check is `perf_protocol.py:244-247` (hash) and `:361-368` (comparison).
No decode rate was measured.

## 2. Evidence

- Model digest unchanged: `814d45e7...` (`W/pins-v2.json` `model_store_pins`).
- `W/show-now-20261122.json` (read after the attempt) against `W/show-v2.json`
  (read for the v2 re-pin): the only differing field is `modelfile`. Its 258
  lines are the same multiset. `PARAMETER top_k 20` and `PARAMETER top_p 0.8`
  moved from lines 54-55 to 59-60; all seven PARAMETER lines stay in one
  contiguous run (lines 54-60), between the TEMPLATE close and LICENSE.
- The PR #28 hash reproduces both observed values from those files:
  `show-v2.json` -> `323b2fce...` (the pin), `show-now-20261122.json` ->
  `d75b8814...` (the observed). Both files are copied byte-for-byte to
  `tests/fixtures/perf/run9-show-20261122/` with their SHA-256 recorded.
- This is the same Ollama 0.40.16 restart reordering PR #28 handled for the
  `parameters` field; `modelfile` carries the same lines as `PARAMETER ...` text
  and was hashed order-sensitively. The new order (`num_ctx` first) matches the
  post-reboot `parameters` order recorded for PR #28.

## 3. Change

`perf_evidence.model_export_sha256_of()` additionally puts each contiguous run
of top-level `PARAMETER ` lines of `modelfile` in sorted order, in place, before
hashing. Both real exports then hash to `3bfd9e86...`.

Still pinned:

- every PARAMETER line's exact text, and how many times it appears;
- which positions in `modelfile` hold PARAMETER lines (a line cannot move
  across a non-PARAMETER line);
- the content and position of every non-PARAMETER line (FROM, TEMPLATE,
  LICENSE, comments, blank lines);
- every other `/api/show` field, hashed exactly as returned; `parameters` as in
  PR #28.

Not sorted: a line that begins `PARAMETER ` inside a `"""` block (TEMPLATE,
SYSTEM, LICENSE), and a PARAMETER line that itself holds `"""`. Block state
toggles on each line with an odd number of `"""`. If Ollama ever printed an
unbalanced `"""`, the block state would invert after it: top-level PARAMETER
lines would stop being sorted (a reorder refuses again, fail-closed), and
adjacent lines beginning `PARAMETER ` inside a later block could be sorted (a
weaker pin for that block's line order only). Both recorded exports are
balanced: TEMPLATE opens at line 6 and closes at 53, LICENSE opens at 61 and
closes at 257, and no other line holds `"""`. UNVERIFIED: whether Ollama
0.40.16 can also reorder lines outside the PARAMETER run; the two recorded
exports show no such change.

## 4. Status of the attempt

`L8-session1-20261122T110725541774Z` is INVALID (infrastructure defect), not
evidence, and is excluded from aggregation for this recorded reason, decided
before any rate existed (it has none). Kept on disk.

## 5. Owner steps after merge (v3 re-pin)

Nothing below is run by the agent. Use new file names; `capture-pins` refuses
to overwrite (`perf_owner_setup.py:145-146`), and the v2 files stay as they are.

```bash
cd ~/projects/Ledger && git switch perf-gate-build && git pull --ff-only
PY="uv run --frozen --extra server python"; WORK=~/projects/Ledger/scratchpad/run9
curl -s http://127.0.0.1:11434/api/show -d '{"model":"ledger-judge-qwen3-4b-8k"}' > "$WORK/show-v3.json"
$PY scripts/perf/setup.py capture-pins --model-export-json "$WORK/show-v3.json" \
  --performance-mode balanced-performance --process-allowlist "$WORK/allow.json" \
  --cuda-guard-reference "qualified incomplete guard: A5 4.9, O6 rehearsal rehearsal-20261121T194223946757Z" \
  --out "$WORK/pins-v3.json"
$PY scripts/perf/setup.py l8-contract --pins "$WORK/pins-v3.json" --out "$WORK/l8-contract-v3.json"
$PY scripts/perf/setup.py manifest --experiment L8 --contract "$WORK/l8-contract-v3.json" --out "$WORK/l8-manifest-v3.json"
```

Checks before the next session:

1. `pins-v3.json` `model_export_sha256` is `3bfd9e86...`, the new hash of both
   `show-v2.json` and `show-now-20261122.json`. If `show-v3.json` gives a
   different value, stop: something other than PARAMETER order changed.
2. `l8-manifest-v3.json` binds the canonical sha256 of `l8-contract-v3.json`
   and hashes the merged `perf_evidence.py`.
3. Point `scratchpad/l8-session.sh` at `l8-contract-v3.json` /
   `l8-manifest-v3.json` (it names the v2 files at lines 20 and 72).
4. A5 requires host smokes per boot (runbook step 3) as before.
