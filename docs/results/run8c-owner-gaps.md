# Run 8C owner setup, report-only prefill, and host sampler repair

2026-10-19. No commit or staging. No real inference or measurement. **L8, L9,
L10 remain NOT MEASURED.** The pre-registration, ADR-022 and contract parameters
are unchanged. This report covers the host sampler task followed by the three
owner-runbook items added during the same work.

## Sources read and prerequisites

- Pre-registration 247-304 and ADR-022 124-135 before implementing prefill.
- Pre-registration 196-199, 314-337, 654-724, and the existing owner runbook's
  pin/hash definitions before implementing owner setup/candidates.
- The original paragraph exists at `scratchpad/perf-guard-probe.ps1:102`.
  Offline reconstruction from that script exactly matches **61,761 bytes**
  and SHA-256
  `1bf95dab70880239a95c873430d264b3c8f17b847b383e5f451bc2d0e8d1a754`.
  That is the registered five-prompt manifest hash, not a hash of the isolated
  paragraph. No missing-text or mismatching-hash prerequisite was bypassed.

No requested item was stopped for an underspecified definition. The three
non-computable pins remain explicit owner declarations rather than guessed
machine observations: performance mode, process allowlist, and CUDA
coverage/qualification reference. Their truth/approval is not established by
nonblank-string validation.

## Host sampler repair

Owner-supplied old-script failure: idle 60 s, four samples, maximum gap 14.86 s
against 3 s, `host_silent`; correct readable data but 13-15 s iterations. No
new real smoke was run here.

Persistent .NET GPU Engine and Processor/_Total counters replace Get-Counter.
One Get-Process snapshot supplies an Id map; a per-iteration lazy cache resolves
paths once per GPU PID, avoiding path lookups for unrelated processes. The counter pool retains
existing counters, disposes missing instances, and skips a counter that vanishes
between enumeration and read. The first NextValue is priming-only; CPU priming
delays the first emitted JSON row, and new GPU counters are omitted until their
second read. Real later zero values are retained. This blind sampling interval
is about one second, and instance discovery can add five seconds plus one
loop's scheduling delay. Short-lived instances can be missed; this does not
establish complete CUDA observability. See the
[NextValue documentation](https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.performancecounter.nextvalue?view=netframework-4.8).

Enumeration uses a **fixed five-second monotonic deadline grid**. Supplied
owner costs give 0.72 s enumeration + 0.81 s reads + 0.317 s AC/GUID/RAM/process
work = **1.847 s**, or about 2.007 s including all 544 new-counter creations,
before JSON/loop/path-access overhead. This leaves budget below 3 s but is not
a measured worst-case guarantee. Settings export is a separate iteration so
its 1.11 s is not added to that path. The pace guard includes serialization
and sleeps only the positive remainder of one second.

Settings cadence finding (reported before coding):

- Pre-registration **316**: "GUID alone does not prove identical settings, so
  export/hash scheme settings too".
- Pre-registration **323**: "AC/RAM/scheme/process/engine/**host CPU
  utilization** checks at **1 s**".
- Contract **101**: `host_period_s: float = 1.0`; **103**:
  `max_host_gap_s: float = 3.0`; **178**:
  `power_settings_sha256: str | None = None`.

Interpretation: the GUID check is per iteration; the export/hash has no separate
per-second cadence specified. Capture at startup and on GUID change is used.
The cache is cleared before refresh; failed exports or a GUID race cannot
reuse its previous hash. **Same-GUID settings edits are not detected.** The
runbook requires frozen settings and explicitly describes the hash as a
snapshot. No guard value was relaxed; JSON remains exactly HOST_KEYS.

## Part 1: implemented, report-only prefill

- Hashed prompt data includes the instruction, exact paragraph/trailing space,
  repeat count 90, measured L1-L5 and warm-up W01-W10 IDs. The measured canonical
  manifest is rechecked against the immutable registered digest before I/O.
- L8 invokes one separate subrun after its two decode runs and their idle
  diagnostics. It reuses the existing reset/preflight/idle/cold/decode-wake
  preparation and registered 90 s stability procedure. Only the report-only
  request stage uses the derived num_predict=40 configuration; decode contract
  objects and all other pins are retained.
- Prefill warm-up stops at the first three consecutive available fresh-token
  rates with sample CV <=5%, with at most ten requests. Missing cached counts
  are never filled with zero. Invalid/out-of-range counters and nonpositive
  durations have no available rate. Fully cached input is N/A.
- Raw request configuration, chunks/output, terminal counts/durations/stop
  reasons, base64 raw responses, IDs, fractions and UNVERIFIED labels remain
  in `prefill.json`/journal. No prefill regression/pass threshold or claim of
  verified stable prefill exists. COMPLETE means diagnostic collection complete.
- Prefill INCOMPLETE does not change the L8 decode exit, verdict, R, B,
  provenance or CV. Aggregate coverage is separate per session; missing or
  duplicate subruns are INCOMPLETE. Even a malformed/unreadable prefill report
  is retained as an INCOMPLETE coverage entry rather than aborting the decode
  aggregate. L9/L10 do not invoke this arm.

Not verified: real cached-counter semantics, model responses/timing, wake
convergence, streaming buffering or hardware behavior. These remain owner-run.

## Part 2: implemented, capture-pins

`setup.py capture-pins` has no owner-input defaults. It takes a required
complete owner-exported `/api/show` JSON file and computes the canonical full
JSON hash offline. The runbook shows the owner's separate metadata-only
export; the command itself makes **no network request**. Missing/ambiguous
exports are refused instead of inventing fields. The PowerShell settings
hash code reuses the sampler's exact Hash-Text and native output handling:
UTF-8, LF-joined lines, no added final newline. Process paths must be explicit
lowercase Windows paths in a required JSON array. Mode and CUDA qualification
are required owner text. The file contains exactly the five registered keys,
all printed for review, and is created exclusively (no overwrite).

Not verified: the owner's actual export provenance, selected mode/allowlist/
qualification, or native powercfg behavior on this machine after this change.
No definition was silently replaced with a guessed value.

## Part 3: implemented, gross observations and candidates

`observe-dose` requires the L8 binding/files, dose 24/16/8, duration, explicit
configured memory clock and output. It never loads a model or generates text.
The owner must already have loaded the model at that dose. It captures real
CLI text before/after an existing GPU loop capture; unreadable/changed
residency or invalid GPU coverage returns 2. Invalid raw GPU observations are
retained labelled; they cannot construct candidates. Outputs are new files
under scratchpad. The requested num_gpu and clock are owner declarations,
not inferred from `ollama ps` or an idle clock sample.

`l9-candidates --kind gross` re-verifies L8 hashes, requires exactly one
observation per dose, checks identity/readability/mode, prints each memory
range and spread, and constructs exact `[min-m, max+m]` intervals from required
nonnegative `--memory-margin-mib`. Negative lower bounds are refused, not
clamped. It preserves frozen B/provenance and other pins; only allowed
injection fields and the declared per-dose memory clock can change. Output
passes `verify_candidates`, has severity orders 1/2/3 for 24/16/8, excludes
control -1, records the margin, observation file hashes and binding hash, and
refuses overwrite. The runner manifest hashes the complete candidate document.

Not verified: real dose residency/clock declarations, loaded/under-load memory
spread, adequacy of the owner's margin or actual candidate performance.
Sensitivity remains **INCOMPLETE: no bound candidate**, per the registration.
`fake-candidates` remains fake-binding/dry-run only.

## Manifest and files

Runner file-hash count: **17 before, 20 after**. Added pinned files:
`perf_prefill.py`, `perf_prefill_prompts.json`, `perf_owner_setup.py` under
`src/ledger/`. Tests pin the new count and prompt-file hash refusal. Old
manifests must be regenerated before owner execution.

Changed: `src/ledger/perf_loop.py`, `perf_protocol.py`, `perf_runners.py`,
`perf_manifest.py`, `perf_fake.py`; `tests/test_perf_loop.py`,
`tests/test_perf_runners.py`; `docs/runbooks/run8c-owner.md`.
Added: the three pinned files above; `tests/test_perf_host_sampler.py`,
`tests/test_perf_prefill.py`, `tests/test_perf_owner_setup.py`; this report.

## Verification and failures

- Initial sampler focused tests: **44 passed, 1 warning in 13.30 s**.
- The generated PowerShell parsed with zero syntax errors. A local development
  check executed that script with entirely fake clock/counter/category/CIM/
  process/power providers, covering steady, scheme-change, export-failure and
  slow-work scenarios. All four passed lifecycle/priming/disposal/pacing/cache
  assertions; generated rows passed parse_host_line and exact HOST_KEYS.
  This was not real host collection and is separate from CI's fake traces and
  encoded-script control checks. The temporary harness first had an invalid
  PowerShell logging interpolation; it was corrected before executing it.
- First new prefill/setup selection: 35 passed, 3 failed because the collector
  artifact method was misnamed `journal_record()`; corrected to the existing
  `artifact()` without changing expected results. Then **38 passed in 2.07 s**.
- Expanded four-file focused selection initially: **75 passed, 1 warning in
  5.34 s**; latest focused run after additional schema/timeout/rate/CV checks:
  **81 passed, 1 warning in 5.72 s**.
- Earlier all-perf invocation (started under the previous task's DB permission)
  was interrupted when the new no-network instruction arrived. It had a failure
  without a completed traceback; it is not a passing validation claim.
- First fake-only broader run: **473 passed, 1 failed, 2 deselected, 1 warning
  in 417.47 s**. Failure: `test_real_block_buffered_child_is_diagnosed_not_scored`
  expected BUFFERED_DELIVERY but got OK, 226 samples, maximum gap 0.03377 s.
  This was caused by this agent setting `PYTHONUNBUFFERED=1` for progress
  reporting: it propagated into the deliberately block-buffered Python child.
  Its isolated rerun without that environment setting passed in 7.13 s.
  No test assertion, duration, buffer behavior or guard was changed to pass.
- Final broader fake-only run used `python -u` for pytest itself
  and `PYTHONUNBUFFERED` unset, preserving the child's intended buffering.
  Real HTTP/Postgres transports are blocked by a temporary verification plugin.
  Database integration files and the two database runner tests are excluded.
  The full non-perf suite is excluded. Result: **481 passed, 2 deselected,
  1 warning in 429.88 s**. This includes corrupt-prefill isolation with identical
  decode B/provenance, all new command refusals, the existing buffering test
  unchanged, and all other selected perf tests. Excluded integration files:
  `test_perf_api.py`, `test_perf_cli.py`; deselected database runner tests:
  promotion path and dry-run import refusal. Their real database behavior was
  not reverified under this task's no-network constraint.
- Ruff check and format check passed on all **12 touched Python files**;
  `git diff --check` and trailing-whitespace scans are clean. Protected specs,
  `perf_contract.py`, and Gates 1-3/core collector/telemetry have no diff.
  The runbook's 13 PowerShell blocks
  parse with zero errors; new setup command help matches the documented args.

No full suite was run. No new real smoke, observation, pin capture, API metadata
request or inference was invoked by this work. Owner acceptance for the host
sampler remains 60 s, maximum gap <=3.0 s and approximately 40 or more samples;
**not claimed passed**.

The temporary verification guard and logs are under
`scratchpad/host-sampler-verification/`; `perf-offline-corrected.txt` is the
final run. Guarding real httpx HTTP transports and psycopg connections prevented
an accidental network fallback while allowing MockTransport/TestClient fakes.
The previous interrupted database test run's teardown state was not inspected
after the no-network instruction.

## Owner staging paths (not executed)

```powershell
git add src/ledger/perf_loop.py src/ledger/perf_protocol.py src/ledger/perf_runners.py src/ledger/perf_manifest.py src/ledger/perf_fake.py src/ledger/perf_prefill.py src/ledger/perf_prefill_prompts.json src/ledger/perf_owner_setup.py tests/test_perf_loop.py tests/test_perf_runners.py tests/test_perf_host_sampler.py tests/test_perf_prefill.py tests/test_perf_owner_setup.py docs/runbooks/run8c-owner.md docs/results/run8c-owner-gaps.md
```
