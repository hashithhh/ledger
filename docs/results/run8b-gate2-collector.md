# Run 8B Gate 2 collector review

Scope: item C only, against accepted Gate 1 commit `f2b3d3d`. This is an
implementation/field inventory, not an amendment of the approved registration
or ADR-022. No registered numbers, prompts, hashes or targets change.
L8/L9/L10 remain **NOT MEASURED**. Fixtures and fake clocks/transports/runners
are **CORRECTNESS ONLY**. No GPU/Ollama command or measurement was executed.

## One residency representation

Both freezing and replay must call `parse_ollama_ps` and store its exact
`Residency` fields:

- `processor_split`: `ollama-ps-text/v1:` followed by the CLI's PROCESSOR field.
- `model_size`: `ollama-ps-text/v1:` followed by the CLI's SIZE field.

Only column padding is removed. The reported precision and CPU/GPU ordering
are retained; no byte conversion, rounding tolerance, inferred offload or
whole-GPU memory is substituted. The versioned prefix participates in the
existing contract hash. Capture refuses a frozen representation with another
prefix, rather than comparing unlike sources. Readable differences remain
outcomes for the pure core; the collector does not turn them into errors.

The CLI was chosen because it directly reports the two fields named by the
approved documents. `/api/ps` is captured separately for full digest, context
and raw byte evidence. The fixture has no literal processor-split field;
`size_vram == size` establishes full GPU residency for that observation.
The [tagged Ollama CLI source](https://github.com/ollama/ollama/blob/v0.35.1/cmd/cmd.go)
confirms equality's meaning and the rounded mixed CPU/GPU display. Recreating
that display from bytes is unnecessary for the selected source. API fields
alone are therefore not used to implement the chosen comparison.

The fixtures agree: CLI 100% GPU/3.9 GB and equal API size/size_vram. API tags
disk size differs from resident API size; that is a different quantity, not
a discrepancy to normalize away. API/CLI observations have separate receipt
times and cannot establish simultaneous physical residency. Silent partial
offload with unchanged reported fields remains **UNVERIFIED**.

No real expected value, loaded-memory interval or B is derived from these
fixtures. All remain unbound in `PerfContract()` until their approved freeze.
L9 must use its separately bound dose contract with the same representation.

## Field inventory

**VERIFIED (fixture)** means the field/shape exists in the owner-captured files
and a correctness test reads it. It does not verify current machine state,
sampling quality, causal interpretation or performance. **UNVERIFIED** means
the current fixtures do not establish that channel/shape or the stated claim.
Raw fields not listed as interpreted are retained opaquely, not used as guards.

| Source | Every interpreted/retained field used by this collector | Status / use |
|---|---|---|
| Captured generate requests | `model`, `prompt`, `stream`, `keep_alive`, `options.seed`, `options.temperature`, `options.num_predict`, `options.num_ctx` | **VERIFIED (fixture)** request shape; effective measured values come from the contract, not the fixture's diagnostic num_predict |
| Generate request additions | `raw`, `options.num_gpu` | **UNVERIFIED (fixture)**; approved pins and [tagged API types](https://github.com/ollama/ollama/blob/v0.35.1/api/types.go) provide primary-source provenance |
| Generate response/NDJSON | `model`, `done`, `response` | **VERIFIED (fixture)** framing, model check and first-complete-object kind; chunk count is never token count |
| Final generate object | `eval_count`, `eval_duration` | **VERIFIED (fixture)** integers; positive decode inputs required; ns units/formula are specified in the approved registration and [tagged API docs](https://github.com/ollama/ollama/blob/v0.35.1/docs/api.md) |
| Final diagnostics | `created_at`, `done_reason`, `context`, `total_duration`, `load_duration`, `prompt_eval_count`, `prompt_eval_cached_count`, `prompt_eval_duration` | **VERIFIED (fixture)** retained verbatim; server wall time never supplies client elapsed timing; context is never replayed |
| Cached-token subtraction | Meaning/calibration of `prompt_eval_cached_count` across fresh/repeated prompts | **UNVERIFIED**; presence/values are verified, subtraction semantics and prefill stability are not; report-only |
| Optional/error response variants | `thinking`, `error` | **UNVERIFIED (fixture)**; synthetic correctness cases only, not evidence of this runtime's behavior |
| `/api/version` | `version` | **VERIFIED (fixture)**; exact server-version pin check |
| `/api/tags` | `models`, each selected model's `name`, `digest`; selected raw metadata including disk `size` | **VERIFIED (fixture)**; full digest pin, disk size retained separately; unrelated metadata is opaque |
| `/api/ps` | `models`, `name`, `model`, `digest`, `context_length`, `size`, `size_vram` | **VERIFIED (fixture)**; exact model selection/digest/context, valid byte values; no residency default or memory bound inferred |
| `ollama ps` | `NAME`, `ID`, `SIZE`, `PROCESSOR`, `CONTEXT`, `UNTIL` | **VERIFIED (fixture)** six-column format; SIZE/PROCESSOR form residency; name/context and digest prefix cross-check; UNTIL opaque |
| Mixed CLI residency / unloaded response | Mixed percentage row, empty models/CLI rows | **UNVERIFIED (fixture)**; mixed format has tagged CLI-source provenance; synthetic absence/partial-residency tests are correctness only |
| nvidia-smi CSV | `timestamp`, `pstate` | **VERIFIED (fixture)**; source timestamp retained as local wall text, never converted to perf_counter; P-state retained |
| nvidia-smi CSV | `clocks.current.sm [MHz]`, `clocks.current.memory [MHz]` | **VERIFIED (fixture)**; exact MHz suffix stripped into integers |
| nvidia-smi CSV | `power.draw [W]`, `temperature.gpu` | **VERIFIED (fixture)**; W/temperature values retained; power is RECORD ONLY, including N/A or unavailable draw |
| nvidia-smi CSV | `memory.used [MiB]`, `memory.total [MiB]` | **VERIFIED (fixture)**; whole-GPU quantities only, never model residency or expected intervals |
| nvidia-smi CSV | `clocks_event_reasons.active` | **VERIFIED (fixture)** hex masks; raw masks preserved; driver-specific physical interpretation/calibration remains **UNVERIFIED** by these fixtures |
| Added nvidia-smi channel | `utilization.gpu`, CSV header `utilization.gpu [%]` | **UNVERIFIED (fixture)**; added for the already-required guard, supported by [NVIDIA's query examples](https://nvidia.custhelp.com/app/answers/detail/a_id/3751/kw/command); runtime/header availability needs owner capture |
| nvidia-smi version text | `NVIDIA-SMI version`, `NVML version`, `DRIVER version`, `CUDA Version` | **VERIFIED (fixture)** names/values; version parser performs no query |
| Conditions JSON | `captured_at`, `free_ram_gib`, `battery_status`, `power_scheme` | **VERIFIED (fixture)** shape; wall timestamp/physical free RAM/raw battery status/raw scheme text preserved; battery status is not invented into an independent AC sample |
| Record-only additions beyond registration | `boot_time`; `ollama_processes[].name`, `.id`, `.start` | **VERIFIED (fixture)** shape; retain all matching processes, including app; missing start/boot values remain N/A, never a new guard |
| Actual serving-PID attribution | Which matching Ollama process owns the listening server | **UNVERIFIED**; process names/start times do not establish server role |
| Required channels absent from these fixtures/adapters | Independent AC reading, scheme-settings hash, frozen executable identities, GPU Engine mappings/activity, host CPU utilization, fan/performance mode, readable default/max/configured power limits, GPU device-name query, Ollama client-version output, `/api/show` exports and effective backend configuration | **UNVERIFIED**; do not fill observations from contract expectations. Valid future run assembly must supply/qualify mandatory guard channels, otherwise exit 2; record-only CPU/configured-limit N/A retains its approved semantics |
| HTTP behavior | Status codes, redirects, reset/timeout/error responses | **UNVERIFIED (owner fixture)**; adversarial tests exercise fake HTTP responses/errors; no live transport qualification |
| Collector-owned timestamps | request start/end, first complete valid NDJSON object, first nonempty response text, GPU query start/receipt, metadata/conditions capture | `time.perf_counter` by default, injectable for correctness tests; **UNVERIFIED** live overhead/phase alignment. UTC and server/nvidia wall clocks are metadata only |

## Timing, persistence and review choices

Request timing starts with `perf_counter` immediately before HTTP dispatch.
UTF-8 and NDJSON are buffered across transport fragments; a valid final JSON
object without a trailing newline is accepted at EOF. First-chunk time is set
after a complete valid response object is parsed, including an empty/thinking
object; first nonempty response text is separately labelled. Non-streaming is
diagnostic only and has no streaming first-chunk metric. No token-latency claim.

HTTPX raw iteration uses identity encoding, no redirects, no environment proxy
and no retries. The HTTPX version, buffering policy and effective request body
are recorded. Socket operations use the approved 120 s timeout and elapsed
monotonic checks reject any request over that bound. This is synchronous I/O:
elapsed checks occur at transport observations/EOF; hard cancellation exactly
at the overall deadline between observations is **UNVERIFIED**, not claimed.

JSONL persistence retains request/config/contract identity, raw response bytes
(base64), timestamped parsed objects, terminal counters/durations, partial data,
HTTP/process status and failure reasons. Nonfinite/duplicate-key/malformed JSON,
missing terminals, resets, timeouts and unreadable observations cannot publish
a pass. File-write failures propagate rather than silently lose evidence.
Writes occur after each request, not between its chunks. Durable owner copies,
run manifests, evidence ingestion and audit integration are later gates.

GPU parsing skips repeated identical headers, keeps raw units/text and never
sorts away bad samples. Unknown/reordered/truncated formats fail. Required N/A
fields remain unreadable; missing/invalid power draw alone does not invalidate.
The nine-column fixture lacks utilization: it can parse correctly but is not
a complete valid guard sample. The additional column is explicitly unverified.

The sampler targets 250 ms with injected process runner/clock/sleep, timestamps
actual receipt and never backfills missed polls. Process cost, perturbation
and achievable cadence remain **UNVERIFIED** until owner validation. More than
one row from a single query is ambiguous (device/sample) and fails closed.
Coverage reuses the approved pure core's gap bounds and whole delayed-interval
accounting, including uncovered start/end boundaries. Scheduling does not
excuse a failed coverage rule.

Open before registered execution: capture/qualify the extra utilization and
mandatory host/settings channels; verify server-PID attribution if needed for
the record-only extra; bind scripts/exports and residency/B only through the
approved owner workflow. Nothing here resolves foreign CUDA visibility,
hidden offload, first-chunk stability or the unexplained between-session shift.
There is no fixture contradiction requiring a changed registered threshold.

## Verification in this gate

- Test-first collection initially failed because the two new modules did not
  exist; adversarial tests preceded their fixes.
- Final focused command: `.venv/Scripts/python.exe -m pytest
  tests/test_perf_contract.py tests/test_perf_gate.py
  tests/test_perf_collector.py tests/test_perf_telemetry.py -q`:
  **275 passed** (183 accepted Gate 1 tests plus 92 new Gate 2 tests).
- Full `.venv/Scripts/python.exe -m pytest -m "not slow" -q`, with the existing
  owner PostgreSQL database on `127.0.0.1:55433/ledger_test`:
  **1054 passed, 7 deselected, 1 warning in 200.94 s**, exit 0.
  **The full suite ran once in this gate.** The warning is the existing
  Starlette/httpx TestClient deprecation. Seven slow tests were not verified.
- Ruff lint/format checks passed for the four new Python files; all eleven
  versioned fixture copies were independently compared with the original
  bytes and SHA-256 hashes. Authored text and `git diff --check` were clean.
- Only new collector/test/fixture/review files were added. Gate 1 code/tests,
  approved documents, owner modules and existing review tests were unchanged.
  No dependency installation, GPU/Ollama execution, measurement, commit or push.

Conclusion: Gate 2 correctness checks are green. Live collection/guard
qualification and L8/L9/L10 remain unverified/unmeasured. Stop at Gate 2.
