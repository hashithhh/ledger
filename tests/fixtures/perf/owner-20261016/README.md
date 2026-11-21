# Owner-captured correctness fixtures

Source: Hashith's `scratchpad/fixtures-20261016-235711/`, captured by
`scratchpad/capture-fixtures.ps1` on 2026-10-16. The eleven captured files were
copied byte-for-byte; `sha256.json` records their original SHA-256 hashes.
Tests check those hashes. This directory is versioned so tests run without
the original gitignored scratchpad.
Local `.gitattributes` preserves captured line endings and permits the
intentional CLI column padding; Git must not normalize the hashed files.

**CORRECTNESS ONLY. These are not L8/L9/L10 evidence, a baseline, a condition
qualification, expected residency or a loaded-memory interval.** Tests read
the existing responses and use fake clocks/transports/process runners. They
do not execute the capture script, GPU queries or model requests.

`nvidia-smi-query.csv` has six samples with a repeated header before each
sample. The nine recorded columns have units; no GPU-utilization column is
present. `conditions.json` has no engine activity, executable identities,
scheme-settings hash or independent AC-status channel. Its historical free
RAM value must never become a contract floor or be described as current RAM.

For `api-ps-loaded.json`, `size_vram == size` means full GPU residency, as
confirmed by the owner and the companion `ollama-ps.txt`. API `size` is not
`api-tags.json` disk size or nvidia-smi whole-GPU memory. No fixture value is
automatically bound into a contract.

See [the Gate 2 field inventory](../../../../docs/results/run8b-gate2-collector.md)
for the chosen CLI representation and every used field's provenance/limits.

Additional owner capture (2026-10-17): `nvidia-smi-query-with-util.csv` is
copied byte-identically from the same scratchpad folder. It contains six
samples with repeated headers; `utilization.gpu [%]` precedes the throttle
mask. This verifies the column's captured format, not guard sensitivity or
the operating conditions. It is CORRECTNESS ONLY, not L8/L9/L10 evidence.

SHA-256 (`nvidia-smi-query-with-util.csv`):
`e2d58b3e859a220a2ea5238cbd3d91091df0b2f4ed175e1f2d00081d9ed38401`
