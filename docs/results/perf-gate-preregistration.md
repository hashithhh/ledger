# Performance gate pre-registration — Run 8A

Status: **APPROVED** — 2026-10-16; approved text = commit 5892565; no L8/L9/L10 measurements run.
Written 2026-10-16 against Ledger `5f0688cc13feb37dd9adc837398b3f374dbaa47a`.
Related decision: [ADR-022](../adr/022-performance-gate.md).

## Amendments after exploratory guard probe (2026-10-16)

Source: owner-run `scratchpad/perf-guard-probe.ps1` and
`scratchpad/guard-probe-20261016-230001/`, plus the owner's supplied findings.
**EXPLORATORY: one unregistered run/session, not L8/L9/L10 evidence.** No
measurement was run by the agent to make this amendment. The original v1 target
rows below remain as history; v2 rows govern the amended proposal.

- **L9 split:** residency-confirmed `num_gpu=24/16/8` becomes gross-regression
  controls, not a fine slowdown ramp; observed losses were about 70–86%, and
  0/8 were indistinguishable. Drop 0 from planned controls; keep the 8B swap as
  an unbound positive control. Sensitivity has no bound candidate. Preserve the
  ≤10% target and ≥15% miss/kill rule; predict INCOMPLETE until a mild candidate
  is found. The old graded-candidate kill is not invoked for an untested arm.
- **Observable load guard:** retain the 5% engine threshold; add a process
  allowlist, VRAM envelope and settled-idle utilization check. Desktop engines
  were visible (idle maximum 1.4%), but known Ollama compute was absent in seven
  samples: foreign CUDA detection remains UNVERIFIED and blocks a claim of
  comprehensive load exclusion. These extra signals do not close that gap.
- **Power/CPU:** replace the unreadable configured 75 W limit with readable
  default/max limits, recorded mode/settings and a proposed draw profile;
  record host CPU utilization. CPU/boost coupling is UNVERIFIED.
- **Coverage:** replace the original 1 s GPU-gap maximum with 2 s, plus a 1%
  time budget for intervals over 1 s; the exploratory maximum was 1.69 s, with
  two gaps over 1 s. Host 3 s coverage stays unchanged. This is an explicit
  observability relaxation, not a change to a metric target/kill threshold.
- **RAM/thermal:** retain 3 GiB, 40°C/70°C and the empirical warm-up rule. Add
  an owner app-closing checklist because 2.76 GiB would fail; 63°C maximum and
  one 21 s cooldown support feasibility, not behavior beyond 90 s.
- **Sessions/baseline:** distribute L8's ten runs and L10's twenty across five
  sessions each; add separate session medians/spread and a >3% AMBER rule before
  trusting B. The exploratory 59.77→63.19 tok/s shift (+5.7%) is unexplained
  and confounded by prompt/app/RAM differences; it does not justify widening
  the 5% allowance or silently replacing B. Existing CV/false-block kills stay.
- **Prefill:** add hashed, report-only `perf-prefill-v1`; subtract cached input
  tokens from the rate numerator. Field presence was observed but values were
  not logged, so runtime semantics remain UNVERIFIED. Separate long-context
  decode from the short workload (about −5.5% in the exploratory comparison).
- **Adoption/evidence:** require the unresolved CUDA/power/VRAM observations and
  sensitivity bindings to be reviewed before enablement; add session/CPU/cache
  provenance. Mirror these changes in ADR-022. All new guard bounds are proposed,
  unvalidated choices; neither document is approved or committed.

### Amendment 2 — outcome-dependent guards removed

The preceding amendment list is retained as history; the rules below supersede
its in-flight draw/resident-memory guard proposals. No metric target, kill
threshold, session rule or workload hash is weakened. L8/L9/L10 remain
**NOT MEASURED** and status remains **PROPOSED**.

- **Power draw:** remove the 70–77 W median from validity guards and demote
  the full idle/active draw profile to RECORD-ONLY evidence. Underuse/offload
  can lower draw as an outcome; draw must never cause exit 2. A future power
  guard needs a new registered justification that its condition is exogenous.
- **Memory split:** retain only unloaded/pre-load 400–900 MiB as the exogenous
  VRAM guard. Withdraw the loaded 3,900–4,900 MiB infrastructure envelope;
  freeze expected residency from L8 with B using the comparison rule in §5.
  Readable mismatch becomes whole-run `residency_changed`, exit 1, independent
  of decode speed/majority; unreadable residency stays exit 2.
- **Precedence/evidence:** state the environment-versus-outcome principle,
  record expected/observed residency and its contract identity, and disclose
  the UNVERIFIED risk of foreign VRAM allocation after a clean pre-load check.
- **L9:** bind per-dose expected residency before its runs; evaluate against
  that dose, not the default. A residency-only failure does not prove speed
  detection. Offload draw remains recorded, never an infrastructure bound.
- **Owner decisions:** recommend exit 1 for `residency_changed` for review;
  leave open whether to investigate the unexplained +5.7% shift before L8.
  The loaded-memory comparison's sensitivity/tolerance remains UNVERIFIED;
  its proposed L8-derived rule must be approved before L8, not tuned afterwards.

### Amendment 3 — separate Ollama residency from whole-GPU allocation

Earlier amendment lists remain unchanged as history. This follow-up to owner
commit `56b5270` supersedes Amendment 2's use of loaded `memory.used` as a
residency-regression trigger. Status remains PROPOSED; L8/L9/L10 remain
NOT MEASURED. No targets, kill thresholds, workload hashes or prompt text change.

- **Ollama-only regression:** only a readable mismatch in `ollama ps` processor
  split and/or reported model size versus frozen expected values can trigger
  whole-run `residency_changed`, exit 1, independently of the speed majority.
- **Whole-GPU memory:** keep the pre-load guard and L8-derived loaded interval,
  but treat a loaded excursion with matching Ollama fields as SUSPECTED
  competing load, exit 2, reason `vram_envelope_exceeded`, never exit 1.
- **Precedence:** failed pre-load/independent competing-load or other validity
  checks, or unreadable required residency, give exit 2. Otherwise an Ollama
  mismatch gives exit 1 even if memory also exceeds its interval; whole-GPU
  memory alone can never create `residency_changed`.
- **Accounting/binding:** separate L10 residency false blocks from exit-2
  memory suspicions/INCOMPLETE; bind L9's expected Ollama fields and memory
  suspicion intervals separately per dose. Residency-only failure still does
  not establish decode detection.
- **Evidence/limits:** retain both timestamped signal streams, expected values,
  intervals, comparisons and reason codes; mirror the rules in ADR-022. Whether
  `ollama ps` split/size can detect silent partial offload that leaves its
  reported fields unchanged is **UNVERIFIED**. No calibrated tolerance is added.

## 1. Authorization and evidence boundary

This document registers a proposed experiment, not a shipping feature or a result.
Hashith must review and approve it, and these documents and the eventual owner-run
measurement script must be committed with status PROPOSED **before measurement**.
No commit is authorized in Run 8A. Recording a commit SHA and owner approval is a
prerequisite for execution, not permission for this agent to commit or measure.
The owner runs all measurement scripts in his own PowerShell; the coding agent
must not launch them, generate model requests, or sit in their measurement path.
Any change after observations gets a new version/row, retaining the original.

Prior evidence is exploratory and already known before this registration:

- Owner-run `scratchpad/perf-probe-20261016-171946/`, with
  `scratchpad/perf-probe.ps1`: warm decode mean 59.77 tok/s, sample SD 0.13,
  CV 0.22%, n=5; all seven requests 58.99–60.13 tok/s. This is **not L8**.
- Owner's supplied “Task 0 machine findings”: apparent approximately 75 W power
  operating point (configured cap later found unreadable), temperature
  34→62°C over about 45 s, and an unexplained earlier 39.8 versus 58.8 tok/s dip.
  Idle/cold prompt-evaluation effects each have n=1; no warm streaming baseline.
  These facts inform the proposals below; they are not independent validation.
- Task 0 Python baseline is **owner-reported**: `python -m pytest -m "not slow" -q`,
  native PostgreSQL 16.2, 779 passed / 7 deselected / 1 warning, 192.87 s.
  The agent did not obtain this Python result itself. Its web verification was
  6 Vitest files / 21 tests passed, lint exit 0, production build exit 0.
  The seven slow tests remain unverified this run.
- Owner restored PostgreSQL outside Windows Temp in `scratchpad/pgvenv3`
  (Python 3.10.11 for pgserver 0.1.4). Ledger tests use `.venv` Python 3.13,
  the surviving `scratchpad/session-20261008/pgdata`, role `ledger`, and port
  55433. The old Temp install lacked timezone data; deletion cause UNVERIFIED.
  Do not run PostgreSQL tests alongside these GPU measurements.

L8/L9/L10 actuals: **NOT MEASURED**. No future section below describes an action
performed in Run 8A.

The later owner guard probe found within-session decode 63.19 tok/s, CV 0.27%
(n=13), versus the earlier 59.77 tok/s/CV 0.22%. It also found about 63.2 tok/s
with 24-token input versus 58.9–59.75 with 1,917-token input. Neither comparison
used the frozen decode manifest, so session effects and input effects cannot
be causally separated. These are exploratory motivation for pins and sessions,
not a measured L8 result or a reason to alter a target after registered data.

## 2. Metrics and measurement location

The measured server is native Ollama on Windows, loopback
`http://127.0.0.1:11434/api/generate`. All measured requests use streaming,
so both timing channels come from the same requests. Preserve the final
`done=true` record with integer server durations, not rounded display values.

| Metric | Definition | Role |
|---|---|---|
| Decode tokens/s | `eval_count * 1e9 / eval_duration` (duration in ns) | PRIMARY gate metric |
| Prompt-eval time | `prompt_eval_duration / 1e9`, seconds; retain prompt/cached counts | SECONDARY, report only in v1 |
| Fresh-token prefill rate | `(prompt_eval_count - prompt_eval_cached_count) * 1e9 / prompt_eval_duration` | REPORT ONLY, separate `perf-prefill-v1` arm |
| Client time to first chunk | Monotonic time from immediately before sending the HTTP request to receipt of the first complete, valid NDJSON response object | SECONDARY, report only in v1 |
| Load and client wall time | Server load duration and monotonic request completion interval | Diagnostics; never substitute for decode rate |

The first chunk can be empty, contain thinking, or contain multiple tokens.
Record its kind and optionally time to first nonempty response text as a separate
field. Neither is called “token latency” or treated as a measured first token.
Client buffering, serialization, transport, and scheduling are included; record
the client implementation/version and flush/buffering policy. Missing or
nonpositive required counts/durations, missing terminal record, malformed stream,
or a request exceeding **120 s** are infrastructure errors, not slow scores.
The timeout is a proposed bound about ten times the exploratory cold wall time;
extreme CPU-offload injections may exceed it and then cannot prove detection.

The decode formula is documented in the
[Ollama v0.35.1 API](https://github.com/ollama/ollama/blob/v0.35.1/docs/api.md).
The [generate endpoint](https://docs.ollama.com/api/generate) describes the server
duration fields and streaming parameter. The
[tagged types](https://github.com/ollama/ollama/blob/v0.35.1/api/types.go) include
the optional cached-prompt count. The owner observed this field name on the
installed server but did not log its values; subtraction semantics on this
runtime remain UNVERIFIED until raw fresh/repeat records establish them. The
exploratory script divided total input count by prompt time, so its published
prefill rates are uncorrected observations, not verified fresh-token throughput.
No first-chunk regression threshold is registered yet: stability is unknown.
Adding a first-chunk gate needs a new approved row before its validation run.

## 3. Pinned workload and cache policy

| Pin | Proposed v1 value |
|---|---|
| Server/client Ollama | 0.35.1; record server `/api/version` and client version separately |
| Model | `ledger-judge-qwen3-4b-8k` |
| Model digest | `208bdc6f1ab86bcc13f626ca68b77c3619c6ca119ec7e00680cab87f39ae4f5e` |
| Context | `options.num_ctx=8192`; confirm actual residency/context before and after |
| Generation | `seed=1`, `temperature=0`, `num_predict=400`, `num_gpu=-1` (automatic) |
| Lifetime/transport | `keep_alive="10m"`, `stream=true`, `raw=false`; no supplied conversation context |
| Concurrency | Exactly 1 request in flight; no parallel cases, retries, or judge |
| Workload | `perf-decode-v1`, 36 unique prompts, three ordered attempts of 12 requests |

Export and hash `/api/show` model template, system prompt, model parameters,
model metadata, and the full effective request configuration before execution.
Unspecified sampler/backend settings are held by these exports and the pinned
binary; log relevant `OLLAMA_*` environment settings and executable hashes.
Temperature zero and a fixed seed do not promise identical outputs or timings.
`num_predict` is a cap: retain actual output counts and stop reasons. Do not pad
responses, discard early EOS, select equal-length outputs, or compare wall times
as if output lengths were constant. Zero tokens is invalid; any short nonzero
response stays in the registered aggregates and is disclosed.

Cache design: **unique user prompts within a complete run**, with the differing
identifier at their beginning. Unload before each independent run and verify
the model is absent before cold load; use no previous `context` payload. Reuse
the same manifest only across runs separated by that verified unload. Warm-up
uses a distinct prompt. No measured prompt is a replay of a warm-up prompt or
another prompt in the same run. This avoids the pilot's identical-prompt cache
benefit; a shared model-template/BOS prefix may still be cached. Record actual
cached counts when available and report prefill alongside them. If unavailable,
mark the cache fraction UNVERIFIED and do not claim fully uncached prefill.
A script that repeats measured prompts or skips unload violates the design:
exit 2. Secondary prompt-eval comparisons require matching cache profiles;
they cannot silently mix cache-warm and fresh-prompt requests.

The following is the complete, offline workload definition, not a measurement
script. Subjects are ordered, ASCII, and indexed from 1:

```json
["GPUs versus CPUs","Hash table collisions","Reliable TCP delivery","Database transactions","Virtual memory paging","Binary search invariants","Cache locality","Public key encryption","Sorting algorithm tradeoffs","Garbage collection","Filesystem journaling","Network congestion control"]
```

For attempt `a=1..3`, then subject index `j=1..12`, render exactly:

```text
{a}:{j:02d} {subject}: Write about 300 words explaining the topic for a technically curious adult. Use concrete examples and complete sentences. Continue until the explanation is complete.
```

There is one ASCII space after the identifier and no trailing newline in a
prompt. The canonical manifest is an array in this iteration order; each object
has keys in order `id`, `prompt`, where `id` is `a{a}-p{j:02d}`. Serialize as
Python `json.dumps(manifest, ensure_ascii=True, separators=(",", ":"))`, UTF-8,
no BOM or trailing newline. Offline verification performed while drafting:
**36 distinct prompts, 7,954 bytes**, SHA-256:

```text
0a40e13543a1e9a3fb4d94f15f62d56a6e73086be6936433899858700dddc77c
```

The owner-run script must regenerate and check this hash before requests.
Do not replace prompts after observing outputs or timings. The subjects are
synthetic workload inputs, not Nexus documents or a claim of realistic traffic.

### Report-only long-prompt arm: `perf-prefill-v1`

Run this as a **separate diagnostic subrun once per L8 session**, after its
decode runs and their idle diagnostics. It never contributes to R, B, L8 decode
CV, L9 sensitivity or L10 false blocks. Its invalidity is reported separately;
it cannot erase a valid decode outcome. Use the same model/digest, Ollama
version, ctx 8192, seed 1, temperature 0, automatic offload, streaming, keep_alive
10m, raw=false and concurrency 1, but **num_predict=40**. Input size is a pin:
the probe's 1,917-token observation is not a promised token count for this arm.

Construction matches the exploratory script. In order `L1` through `L5`, join
the ID, one space and this instruction, then a single LF (`\n`):

```text
Read the following text, then reply with exactly one short sentence summarizing it.
```

Append the paragraph below exactly **90 times**, with one ASCII space after
each final period, no added line separators and no trailing newline:

```text
The scheduler assigns runnable tasks to processors while the memory manager tracks pages, caches and permissions across address spaces.
```

Each `prompt` is thus `ID + " " + instruction + "\n" + paragraph_with_space*90`.
Canonical manifest: five objects with keys `id`, `prompt` in that order, same
JSON/UTF-8 serialization as decode. Offline construction: **61,761 bytes**,
SHA-256:

```text
1bf95dab70880239a95c873430d264b3c8f17b847b383e5f451bc2d0e8d1a754
```

Unload/reset and use the same condition checks and 90 s decode wake/stability
procedure before this subrun. Then warm prefill using distinct IDs `W01..W10`
and the same instruction/paragraph construction, num_predict=40. Stop at the
first three consecutive fresh-token prefill rates with sample CV ≤5%; maximum
ten requests. This **proposed, UNVERIFIED diagnostic warm-up rule** is looser
than decode's 1% because the exploratory last three uncorrected prompt times
were 0.592/0.592/0.593 s but cached counts were absent. It is not a latency-gate
threshold. A failed warm-up leaves the prefill arm INCOMPLETE, not a regression.
Then record the five unique-ID measured requests, without prompt repeats or
conversation context. Shared-template cached tokens are measured/subtracted;
no claim that unique IDs eliminate every cached token.

Retain raw total/cached counts, durations, IDs, outputs, stop reasons and cache
fractions. Until the count semantics are calibrated, report durations/counts
and label the computed fresh-token rates UNVERIFIED; do not declare stable
prefill from them. Missing cached count, cached count outside `[0,total]`, or
nonpositive duration makes fresh-token rate unavailable. Zero uncached tokens
means fully cached: report N/A for fresh throughput, never a flattering rate.

Calibration plan before prefill could ever gate: owner separately approves a
raw-JSON fresh/exact-repeat check with fresh IDs, verifies cached-count behavior
and client streaming buffering, then measures within/between-session prefill
noise with this manifest. Only afterwards may a **new approved, committed row**
specify its allowance, target, kill, prediction and detection/false-block tests
before running them. No prefill or first-chunk gate threshold is set here.

## 4. Conditions, thermal coverage, and empirical warm-up

These limits are **design judgements for owner review**, not measured operating
guarantees. Do not silently raise them to get a valid run.
Guards must be properties of the environment or of the contract, never
functions of the measured speed or its direct consequences;
`residency_changed` is a contract violation, not an environment failure.

| Guard | Required condition | Rationale / uncertainty |
|---|---|---|
| Power | AC online throughout, plus battery status recorded; active scheme GUID `7d643745-3b0c-497d-b3cc-c8720ea1d3f9` (Acer) | Matches the owner pilot; GUID alone does not prove identical settings, so export/hash scheme settings too |
| RAM | Available physical RAM at least **3 GiB** throughout | Below the 4.16 GiB pilot, with roughly 1.4 GiB margin over the reported 1.6 GB pressure incident; adequacy UNVERIFIED |
| Cold starting temperature | At most **40°C** immediately before unload/load sequence | Pilot idle 34–36°C plus a small 4–6°C allowance; reproducibility bound, not a device safety rating |
| During-run temperature | At most **70°C** at every sampled point | Later probe sampled 63°C maximum over 90 s; longer behavior UNVERIFIED |
| Hardware/settings | Same RTX 4050 Laptop, driver 595.97, 6,141 MiB, recorded fan/performance mode; readable default/max power limits **60/75 W** | `power.limit` is N/A, explicitly permitted as unavailable; configured/effective cap is not proven by these fields |
| Pre-load VRAM | **400–900 MiB** `memory.used` with the model verified absent, before loading it | Exogenous proposed envelope around 630 MiB idle; sensitivity/false alarms UNVERIFIED. This guard does not apply to loaded-model memory |
| Competing work | Observable checks below, plus owner declaration of no competing compute/3D/video work; no concurrent tests/builds/judge | Foreign CUDA activity is **UNVERIFIED** with available counters; no claim of complete exclusion |
| Telemetry | GPU state/clocks/power/temperature/utilization/**memory.used**/throttle bits at **250 ms**; AC/RAM/scheme/process/engine/**host CPU utilization** checks at **1 s** | CPU/power-budget coupling UNVERIFIED; CPU is recorded, not an invented CPU-load pass threshold |
| Coverage | GPU gaps **≤2 s**; total duration of GPU intervals **>1 s ≤1%** of monitored duration; host gaps **≤3 s** | Explicit amendment from 1 s: observed maximum 1.69 s and two delayed intervals among 1,553 samples; 2 s tolerates that maximum with 0.31 s headroom. Sensitivity to hidden short interference UNVERIFIED |
| Warm-up | Satisfies the rule below before scoring | Prevents mixing wake/cold/ramp observations with steady state |

Owner pre-run checklist: save work and close optional ChatGPT/Claude/Codex,
WhatsApp, browser/Edge WebView hosts, Rainmeter and other GPU-using desktop apps;
close optional Acer UI apps only after recording the performance/fan mode, and
do not stop required control services. The owner, not the coding agent, does
this. Confirm ≥3 GiB free RAM afterwards or exit 2; do not lower the floor to
admit the observed 2.76 GiB. Freeze the remaining idle-process allowlist,
executable identities and Windows GPU Engine counter mapping before requests.

Use these independent, proposed competing-load signals:

- Non-Ollama engine utilization **>5% in two successive 1 s samples** invalidates
  the run even for allowlisted processes. Unexpected process identities require
  review/exit 2, not an automatic allowlist update. The observed idle maximum
  was 1.4%; 5% leaves 3.6 percentage points above that one-session observation,
  not a calibrated relationship to the 5% decode allowance.
- Exogenous `memory.used` check: **400–900 MiB unloaded/idle before model
  load**, after verifying model absence. Outside this proposed envelope or an
  unreadable baseline returns exit 2. Its sensitivity/false-alarm rate is
  UNVERIFIED; it is meant to flag pre-existing foreign allocation. Once the
  model is loaded, whole-GPU memory and Ollama's own residency are evaluated
  separately under §5; neither uses the withdrawn 3,900–4,900 MiB guard.
  Do not apply the pre-load envelope between requests while the model remains resident.
- Loaded whole-GPU `memory.used` outside its separately frozen interval with
  matching `ollama ps` split/size is a **SUSPECTED** competing-load condition:
  exit 2, `vram_envelope_exceeded`. It is not proof another app caused the change
  and cannot trigger a residency regression. Apply the joint precedence in §5
  if the Ollama fields also mismatch; do not treat the memory suspicion itself
  as an independently proven competing-load failure in that combined case.
- During an explicit **10 s no-request idle check** before load, and other
  no-request intervals that exist naturally, ignore the first **2 s** for GPU
  reading lag. Overall GPU utilization **>5% for two successive 1 s checks**
  then invalidates the run. Ten seconds permits multiple settled samples; the
  2 s allowance exceeds the earlier imprecise subsecond ramp. Sensitivity is
  UNVERIFIED. Do not insert long gaps between scored requests to obtain samples.

Readable counters, memory, utilization and process identities are mandatory;
unavailable required signals return exit 2. WDDM compute-app presence/memory N/A
and unusable `pmon` are recorded limitations, never evidence of competing load
or its absence. The owner saw about twenty benign GPU contexts, while known
Ollama compute was absent from seven Windows engine samples. **Foreign CUDA
compute detection remains UNVERIFIED.** Before registered gate enablement,
demonstrate a known foreign CUDA workload is detected, or obtain an explicit
owner-approved new registration accepting a qualified, incomplete load guard.
The current proposal does not claim all such load is observable. No exploratory
CUDA test is authorized by this document.

Residual risk: another application can allocate VRAM **after** a clean
unloaded baseline, with or without changing Ollama's residency. The baseline
cannot see that event; independent competing-load coverage, especially for
foreign CUDA compute, is **UNVERIFIED**. Whole-GPU memory adds a suspicion
signal, not a causal diagnosis. If Ollama's reported fields still match, an
out-of-interval memory observation gives `vram_envelope_exceeded`/exit 2, not
a false residency regression. If both differ and no independent guard failed,
the Ollama mismatch gives `residency_changed`/exit 1. Independently failed
competing-load/pre-load checks instead give exit 2. Reduced power draw alone
still establishes neither infrastructure failure nor residency change.

Power draw, including idle-versus-active profiles and the former 70–77 W
reference, is **RECORD-ONLY** (§7). It cannot invalidate a run or produce
exit 2; unavailable draw is recorded as N/A, not a validity failure. Mandatory
coverage checks concern timestamps and required guard/residency channels, not
whether a record-only draw value is available.
A future power guard requires a new registration justifying why it
is exogenous; no replacement workload-dependent power threshold is proposed.

Idle bit **0x1** is allowed when no request is in flight, **including in P0**;
the probe had 236 such P0 samples. P8 during idle/wake, zero mask, and SW
power-cap bit **0x4** during generation are expected, not failures.
Hardware/software thermal slowdown, hardware power-brake, or any
active reason not identified as idle or the registered SW power cap invalidates
the run. Record the raw bit mask and the driver-specific mapping; unreadable
bits invalidate it. SM clock variation alone is reported, not filtered. Retain
memory clocks; any active-generation sample different from the pinned 8,201 MHz
memory operating point is invalid, with idle transitions separately labelled.
Pin observed 8,201 MHz, not `clocks.max.mem=8001`; all 633 exploratory P0
samples used 8,201 MHz. The old configured-cap assertion is removed: default
60 W/max 75 W and draw above the default do not establish Dynamic Boost or an
effective fixed limit. Boost behavior and CPU-budget dependence are UNVERIFIED.
Active generation means the server's decode interval where it is observable;
otherwise exclude the first and last **1 s** of each request from that clock
guard, record the exclusion, and mark exact phase alignment UNVERIFIED. This
allowance addresses the pilot's subsecond wake/sample lag, not throttling.

Each independent run follows this order:

1. Cool to the start bound and validate non-VRAM environment conditions. Unload
   and verify model absence, then perform the unloaded idle/VRAM checks before
   loading it with one cold request using the warm-up prompt below. Save that
   request as `cold` only; never apply the pre-load envelope to a loaded model.
2. Issue throwaway requests with the same prompt and configuration until at
   least **90 s** of continuous warm-up have elapsed and at least six warm-up
   requests have completed. The cold request does not count. No intentional
   gap exceeds 1 s. The six most recent warm-up requests form two nonoverlapping
   windows of three. Each window's sample decode CV must be at most **1%**;
   their mean decode rates must differ by at most **1%** relative to the first;
   their median GPU temperatures must differ by at most **2°C**. Stop warming
   at the first qualifying window. Maximum: **30 requests or 300 s**, whichever
   comes first; failure to stabilize is exit 2. Record every warm-up request,
   how many it took, window values, and the reason for stopping.
3. Run all three 12-request attempts without re-warming or changing parameters.
   The full measured interval must exceed **45 s**. If short outputs make it
   shorter, the workload is inadequate: exit 2 and propose a new workload;
   do not extend it after seeing the result. Record first/last thirds and
   temperature distributions to expose continued thermal drift.
4. Only after scoring data is complete, retain the model, wait **60 s**, make
   one separate `first_after_idle_60s` warm-up-prompt request, then one `wake`
   throwaway and one `after_wake` diagnostic. Never include these in the gate.

Exact warm-up/diagnostic prompt, with no trailing newline:

```text
Wake calibration: Explain how a computer executes a program, in about 300 words. Use concrete examples and complete sentences. Continue until the explanation is complete.
```

Ninety seconds is twice the pilot's approximately 45 s heating span. The 2°C
plateau rule allows about two integer sensor steps while asking for empirical
thermal stability. The 30/300 limits bound failed stabilization, not permission
to select a lucky restart. This rule could prove too strict; that is a reported
infrastructure result requiring owner review, never an automatic relaxation.
Repeated warm-up prompts intentionally warm their own cache; their secondary
prefill/chunk timings do not establish fresh-prompt stability.

L8 retains the complete cold-to-hot trace: cold load, heating/wake requests,
plateau, measured steady state, and idle-gap diagnostics. Report ramp bins
separately from steady state. All three experiments last longer than the
pilot's heating span; the cold ramp and the hot plateau are both observed.
Do not discard post-warm-up speed outliers as “bad conditions” based on the
rate itself: that would hide L8 noise or L10 false blocks. Only the independent
guards above invalidate measurement; retain invalid trials and their reasons.

**Any guard failure anywhere in a run invalidates its entire performance
verdict: exit 2, never pass or regression.** Validate the complete trace before
publishing a decided performance result. See ADR-022 for the distinction from
the existing quality gate's regression/error precedence.
Here “guard” excludes recorded power draw and readable residency mismatch;
the latter means **Ollama's own split/size only** and is the run-level outcome
below. Loaded whole-GPU memory suspicion follows the explicit joint ordering
below; it is not an unconditional independent guard that overrides that outcome.

## 5. Frozen aggregation and gate rule

For attempt `a`, use all 12 measured requests:

```text
R_a = sum(eval_count) * 1e9 / sum(eval_duration)
G_run = median(R_1, R_2, R_3)
sample_CV(values) = 100 * sample_standard_deviation(values) / mean(values)
```

This weights requests by server decode duration. Also retain every per-request
rate and actual length; do not average rounded tok/s, pool cold requests, remove
outliers, or infer first-token timing from aggregate server durations.

After a valid L8 PASS **and the session checks below**, freeze
**B = median of its 30 attempt rates**, with
artifact/configuration hashes and owner promotion. This formula is registered
now; the numerical B does not exist yet. It is never the pilot's 59.77 tok/s.
Each performance attempt passes iff `R_a >= 0.95 * B`; equality passes. Run one
promoted **workload case**, `k=3`, `min_passes=2`, preserving ADR-018's majority
policy. All three attempts are collected, even if two already decide the case,
because late telemetry could invalidate the run. No automatic retries.

### Residency contract and run-level decision

At B-freeze, record and approve expected model residency with the baseline:
the `ollama ps` CPU/GPU processor split and reported model size. Separately
freeze the loaded whole-GPU `memory.used` suspicion interval. That interval is
**not** Ollama's own residency and is never a regression trigger. The exploratory
**100% GPU, approximately 4,414 MiB, 3.9 GB** is a prior observation,
**not the registered expected value**.
Expected residency is not refitted to a candidate's observations.

Proposed binding rule, to approve **before L8**: retain all comparable loaded
observations from the ten valid L8 runs, from completed cold load through the
end of scored work, excluding declared loading/unloading transitions. Freeze
their observed minimum/maximum whole-GPU `memory.used` as the suspicion interval,
with no post-hoc expansion, and their **Ollama CPU/GPU split and model size** as
exact expected residency fields. If split/size are not consistent across these
L8 observations, report AMBER and do not freeze/promote B. This rule sets the construction before the
numbers exist; resulting values and artifacts are frozen with B. Normal VRAM
variation, rounding, sampling alignment and false-positive sensitivity are
**UNVERIFIED**; approve a different construction in a new row before L8 if
needed, never choose a tolerance after a candidate fails.

For replay, compare readable, timestamped residency at completed load and
throughout the model-resident scoring window against that frozen contract:
**only the `ollama ps` processor split or reported model size differing from
its expected field is a residency mismatch**. Whole-GPU `memory.used` includes
desktop applications and is compared separately to its suspicion interval.
Collect processor split/size at the existing 1 s host cadence, alongside
250 ms total VRAM samples; record comparison checkpoints/phase alignment and exclude only declared
load/unload transitions, never inconvenient steady-state samples. The script
and observation cadence's ability to catch brief changes remains UNVERIFIED.
Whether `ollama ps` split/size is sensitive enough to detect silent partial
offload that does **not** alter its reported fields is **UNVERIFIED**. Do not
infer a match at the physical layer or invent a calibrated tolerance from
unchanged rounded fields; the comparison is exact at the reported precision.

For **post-freeze replay (L9/L10 and a future enabled gate)**, final decision
after all independent guards and required evidence checks:

1. The pre-load VRAM baseline guard, an independent competing-load guard or
   another validity check fails, expected Ollama residency/memory interval is
   unbound, or required evidence (including observed `ollama ps`) is unreadable:
   **exit 2**, with the reason. An unreadable sample is never an assumed match
   or `residency_changed`.
2. Otherwise **any readable mismatch in Ollama's own processor split and/or
   reported model size latches the whole run as REGRESSION, exit 1, reason
   `residency_changed`, regardless of speed**. This takes precedence even when
   whole-GPU `memory.used` is also out of interval, because the pre-load
   baseline passed and no independent competing-load/validity guard failed.
   The memory excursion is retained as suspicion evidence. It is
   not one failed attempt and cannot be voted away by 2-of-3. Preserve all
   available attempt rates/other reasons; collect all three when possible.
3. Otherwise, if Ollama's fields match throughout but any loaded whole-GPU
   `memory.used` is outside its interval, return **exit 2**, reason
   **`vram_envelope_exceeded`**, for SUSPECTED competing load. This is not an
   exit-1 outcome, even if decode was slow; whole-GPU memory alone never
   converts a run to `residency_changed` or any other regression.
4. Only if Ollama residency matches and the memory suspicion check passes
   throughout, apply the unchanged decode rule:
   at least two of three attempts pass → exit 0; otherwise exit 1 for decode.

Record expected versus observed **Ollama** fields and, separately, whole-GPU
memory/interval, timestamps, contract hash and each comparison/reason. L10
counts only valid **Ollama split/size-based** `residency_changed` outcomes as
residency false blocks (alongside the unchanged decode false blocks), with
reasons broken out. `vram_envelope_exceeded` belongs to exit 2/INCOMPLETE and
does not count as a false block; do not report a 20-valid-run PASS with such
slots. When both signals differ, apply the ordering above. L8 establishes the proposed residency
contract; it cannot use a numerical expected value that has not yet been frozen.
An L8 mismatch/variation is retained for its binding/AMBER review, not erased.
L8 is the baseline-establishment experiment, so absence of a not-yet-frozen
expected residency is not itself an L8 infrastructure error; unreadable actual
residency still is. The consistency check and original noise/session thresholds
decide whether a residency contract and B can be promoted together.

The **5% allowance** is five times the proposed 1% acceptable CV: a practical
noise margin while leaving a 10% slowdown twice the decision allowance. It is
an engineering proposal, not a normality assumption, a significance test, or a
false-block guarantee. L9/L10 must validate it. Per-prompt changes can cancel in
this aggregate; v1 only claims to detect whole-workload decode regressions.

### Separate sessions and baseline trust

L8: **five separate sessions, two independent runs per session** (10 runs/30
attempts total). L10: **five later sessions, four scheduled runs per session**
(20 runs), using the same B. Each experiment spans **at least three calendar
days**, with sessions at different times and at least **four hours apart**;
at least two sessions follow a reboot, and at least two do not. Vary normal
pre-check app state but close optional apps and re-establish every pin/guard
before measuring. Record reboots, app changes, free RAM, CPU activity and mode
settings. These are proposed sampling choices to avoid one contiguous session;
their adequacy for longer-term reproducibility remains UNVERIFIED. No session
may be omitted because its rates differ.

For each session report all attempt/run rates, their within-session CV, and
`S_s = median(G_run in session s)`. Report **session spread separately**:

```text
spread_pct = 100 * (max(S_s) - min(S_s)) / median(S_s)
offset_s_pct = 100 * (S_s / B - 1)  # L10 only; B is already frozen
```

**Spread >3% is AMBER**, even if pooled CV is ≤1%. In L10, any absolute session
offset from B >3% also triggers AMBER for baseline trust. Three percent retains
2 percentage points of margin below the 5% allowance; the exploratory +5.7%
shift would warrant review, not widening the contract. This is an engineering
bound, not a diagnosed session-effect distribution. Pooled CV is still reported
and the original >3% CV kill still applies: a kill outranks an AMBER warning.

Do not promote B unless all ten L8 runs are valid, both original CV targets
pass and session spread ≤3%. In L10 retain every valid pass/false block against
the original B; a speed-based session warning **does not invalidate individual
runs, erase false blocks or create exit 2**. At experiment review, AMBER blocks
feature enablement unless a stronger kill already applies. If B is not portable
across sessions, STOP for an owner decision and a new registration (potentially
better conditions or a revised baseline design). Do not normalize by current
session speed, select a favorable baseline, or refreeze B automatically.

## 6. Targets, kill thresholds, and predictions — no actuals yet

Threshold equality belongs to the less severe band unless stated otherwise.
An infrastructure-invalid experiment is INCOMPLETE, not PASS or a kill verdict.
For intermediate results, report AMBER and STOP for owner review. A kill means
stop feature enablement and redesign under a new registration; never tune this
row after its result.

**Original v1 rows — preserved, superseded for future execution by v2 below.**
The original prediction was made before the guard probe, not after it.

| Row | Registered experiment | Target | Kill threshold | Prediction before running |
|---|---|---|---|---|
| L8-v1 noise | **10 independent unchanged-server runs**, each with cold/hot coverage, warm-up, and 3×12 measured requests; concurrency 1. Compute CV of the ten `G_run` values and separately of all 30 `R_a` values. The worse CV controls the verdict. Also report per-slot variability and early/late drift. | Worse CV **≤1%**, all 10 runs valid | Worse CV **>3%**: stop enabling a hardware gate on this setup | **0.2–1%** under controlled conditions; higher long-run thermal noise remains plausible |
| L9-v1 detection | First validate candidate dose-response as below; then **5 full gate runs per eligible dose** against frozen B. Report achieved slowdown and caught runs for every dose, including misses. | Smallest achieved slowdown caught in **≥4/5** runs is **≤10%**; at least one eligible dose in `(5%,10%]` must exist to establish this target | An eligible slowdown **≥15%** caught in **<4/5** runs; or no candidate yields a repeatable graded slowdown | Smallest repeatably caught slowdown **6–10%**; offload changes may be too coarse, and this could be INCOMPLETE |
| L10-v1 false blocks | **20 scheduled full gate runs** on the unchanged native Ollama/model/configuration, all against the same frozen B, under the same guards; real timing variation, no fake judge or timing replay | **≤1/20** false blocks (≤5%), all 20 valid | **≥5/20** false blocks (>20%); 2–4/20 is AMBER | **0–1/20**; the unexplained interactive dip is a reason this prediction may fail |

**Active amended proposal — no L8/L9/L10 observations exist.**

| Row | Amended experiment | Target | Kill / review rule | Prediction after exploratory probe, before registered measurement |
|---|---|---|---|---|
| L8-v2 noise | Same 10 runs/30 attempts and worse pooled run/attempt CV, now 5×2 sessions; report within-session CV and session spread separately | Original worse CV **≤1%**, all ten valid, session spread **≤3%** | Original worse CV **>3%** kills; spread **>3%** adds AMBER; no B promotion on AMBER | Within-session CV **0.2–1%** remains plausible; pooled CV/session spread are **UNVERIFIED**, with AMBER a material risk |
| L9-v2 gross detection | Residency-eligible `num_gpu=24/16/8` versus automatic offload; 8B only after binding its digest/configuration; 5 full gate runs per control | At an achieved slowdown **≥15%**, catch **≥4/5**; this supports gross detection only | Preserve **≥15% caught <4/5** kill; invalid controls are INCOMPLETE | Large offload losses likely to be caught; effect/repeatability on the registered manifest **UNVERIFIED** |
| L9-v2 sensitivity | No candidate currently bound in `(5%,10%]`; bind one only after further owner-approved exploratory work and a new committed proposal row | Preserve smallest achieved slowdown caught **≥4/5 ≤10%**, with a tested eligible dose in `(5%,10%]` | Preserve **≥15% miss** kill; no viable graded candidate after registered testing still kills; an unbound/untested candidate is **INCOMPLETE**, never a sensitivity PASS | **INCOMPLETE unless a mild repeatable candidate is found**; original 6–10% prediction is withdrawn for this amended row |
| L10-v2 false blocks | Same 20 unchanged-server runs, now 5×4 later sessions, fixed B, all chronological outcomes retained | Original **≤1/20**, all valid; session trust checks must also pass to enable | Original **≥5/20** kills, 2–4 is AMBER; session spread or absolute B offset **>3%** adds AMBER | Within-session stability does not establish a cross-session prediction; **0–1/20 is UNVERIFIED**, session AMBER is plausible |

L8's 1% target is about 4.5 times the small pilot CV (0.22%), allowing longer
and warmer runs. The 3% kill is three times that budget, bringing variability
uncomfortably close to the 5% decision allowance. These are proposed utility
limits, not confidence bounds inferred from n=5. Between 1% and 3% L8 is AMBER:
do not freeze/promote B or proceed to L9/L10 without a new owner decision.

Ten independent L8 runs are a feasible first run-to-run sample, not proof of a
stable distribution. Each cold/hot sequence is retained to expose temperature
dependence. The 10% L9 target allows a factor-two gap above the gate allowance;
the 15% kill tests failure on a conspicuous, factor-three slowdown. Five repeats
and 4/5 detection tolerate one miss but are only a small-sample screen.

L10 uses the existing L5b utility bands for consistency, but it measures real
server timing, not the deterministic quality fixtures. Report false blocks as
`exit_1 / valid_runs`, plus all 20 scheduled outcomes and the count of exit 2.
Any infrastructure-invalid slot makes the 20-run target INCOMPLETE; do not
replace it silently or call it a pass. No rerun of a valid false block is allowed.
Report an exact binomial 95% interval and chronological results. Even 0/20 has
a one-sided 95% upper bound of about **13.9%**: it cannot prove a population
false-block rate ≤5%, and serial correlation may further weaken that model.

### L9 gross controls and unbound sensitivity candidates

Before detection runs, freeze the exact candidate configuration and artifact
hashes in an append-only candidate manifest, committed and owner-approved.
Missing bindings are execution blockers, not permission to choose doses after
seeing detection results. The original v1 plan to use `num_gpu` as a fine graded
slowdown arm is explicitly superseded: the probe verified **residency**, not
small or evenly spaced speed losses.

| Candidate | Proposed doses and evidence | Limit / prerequisite |
|---|---|---|
| Gross offload arm | Same pinned 4B; control `num_gpu=-1`, then **24,16,8**, verified by actual residency each time | Owner observed GPU residency 100%→63%→45%→28% and decode about 63→16–19→10–11→8–10 tok/s (two requests per dose). Eligible **by residency for gross controls only**; not validated on this manifest. Dose 0 is omitted because it did not separate from 8. |
| 8B model swap | `qwen3:8b` versus the pinned 4B control; record its full digest, quantization, ctx, actual offload, and residency | Owner reports about 5.2 GB; exact digest/residency **UNVERIFIED**. This is one positive-control contrast, **not a graded candidate by itself**. Extra graded 8B variants require a new approved row. No model download authorized. |
| Sensitivity knobs, not doses | KV-cache type, flash-attention toggle, `num_batch`, other server-configuration changes; optionally controlled contention after observability is established | Supported settings, executable/configuration hashes and **effect sizes on this card UNVERIFIED**. No candidate/dose is bound. Requires further owner-approved EXPLORATORY probe, then a new approved registration before L9 sensitivity validation. The old 0/25/50/75% contention schedule is withdrawn, not a proven mild intervention. |

For each bound candidate dose, obtain five calibration pairs of one unchanged
control attempt and one injected attempt, each with the same 12 slot-1 prompts,
reset/cool/warm sequence and guards. Fixed pair order: **BC, CB, BC, CB, BC**,
where B is unchanged and C injected. Recheck/reset after every condition change.
This calibration is part of L9 and is owner-run only. Define per pair
`d = 100 * (1 - R_C / R_B)` and report all five d values. Calibration cannot
change B, the 5% allowance, targets, prompts, or detection outcomes.

For **gross controls**, verify intended residency and calibrated achieved d;
apply the ≥15% detection/kill criterion only when that effect is actually
established. Do not require their rate losses to be monotone or pretend that
residency grading proves fine sensitivity. For a **future sensitivity arm**,
retain the original eligibility rule after its specific doses are registered:
at least three distinct nonzero achieved doses, whose
median slowdowns strictly increase in the proposed severity order, adjacent
medians differ by at least **2 percentage points**, and adjacent slowdown
interquartile ranges do not overlap (quartiles by linear interpolation).
Two percentage points is twice the acceptable L8 CV, a proposed resolution
floor; nonoverlap adds an empirical repeatability check, not a significance
claim. Failing doses/candidates and all raw calibration pairs remain reported.
Unsupported options, OOM, guard failures or timeout are infrastructure failures,
never successful injected regressions. No viable graded candidate **after
registered sensitivity testing** means that kill applies; no bound candidate
means sensitivity remains INCOMPLETE. Gross success cannot substitute for it.

Detection uses **fresh** full gate runs, dose order as above, five rounds with
each eligible dose once per round. Use the calibrated median achieved d to
name a dose; also report contemporaneous unchanged controls before/after each
round. A round whose control median differs from B by more than **3%** is
INCOMPLETE for attribution, not evidence the dose was caught; retain all gate
outcomes. Three percent matches the L8 kill budget and is fixed before running.
Report every achieved dose, calibration distribution, gate outcome and control
drift. “Smallest caught” means the smallest tested eligible median d meeting
4/5, not interpolation to an untested threshold. If coarse doses skip 5–10%,
the sensitivity target is INCOMPLETE even if much larger slowdowns are caught.

L9 declares narrowly scoped exceptions to the model/offload/competing-load
pins for its **injection arm only**. Record them as intentional interventions;
bind **per-dose expected `ollama ps` processor split and reported model size**,
a separate per-dose whole-GPU memory suspicion interval, and memory-clock
settings before those runs. Evaluate `residency_changed` against the dose's
Ollama fields, **not the default model's residency**. Per-dose `memory.used`
is evidence and an exit-2 suspicion signal only; it cannot trigger regression.
Observed 3,250/2,485/1,775 MiB at 24/16/8 are exploratory points,
not yet calibrated bounds. No offload-specific power-draw guard is required
or permitted by this proposal; record its idle/active profile only. A dose
with unreadable/unbound required fields returns exit 2. With all independent
guards passing, an Ollama split/size mismatch returns exit 1 even if memory is
out of interval; memory out of interval with matching Ollama fields instead
returns `vram_envelope_exceeded`/exit 2. **A residency-only exit 1 does not count as
successful L9 decode detection**: report the unchanged 2-of-3 speed decision
separately, and establish dose residency matches for the sensitivity/gross
speed claim. All other guards still apply. These residency bindings remain
UNVERIFIED prerequisites. Unchanged controls and L8/L10 use the frozen baseline
contract. A changed model name does not authorize an unnoticed digest change.

## 7. Evidence to retain with every number

Store raw server JSON/NDJSON, client monotonic timestamps and wall-clock/UTC
correlation, prompt ID/hash, request/attempt/run/phase IDs, actual token counts,
durations, stop reason, cached count or explicit unavailable status, configuration
hash, and outcome. Each aggregate must link to its constituent requests and
the full condition trace, not just a before/after GPU screenshot.

Each request and aggregate must resolve to: Ollama server/client versions,
model name/full digest and exports, ctx, driver/device/VRAM, AC status, active
power scheme and settings hash, free RAM, starting and during-run temperatures,
P-state, SM/memory clocks, power draw/profile, readable default/max limits and
explicit unavailable configured limit, GPU/host CPU utilization, VRAM envelopes,
session/reboot/app state, raw throttle bits,
all GPU-using processes with activity evidence, and approved injection identity
if any. Record fan/performance mode, local software versions, git commit,
script/workload hashes, start/end, sampling gaps and warm-up count.
Power draw and idle/active profiles are **RECORD-ONLY**, not validity thresholds;
retain the former 70–77 W proposal solely as amendment history/exploratory
reference. Store pre-load VRAM validity separately from frozen expected and
observed **Ollama processor split/reported model size**, and separately store
whole-GPU `memory.used` and its frozen suspicion interval. Both streams must
retain raw values, timestamps, phase/checkpoint alignment and baseline/per-dose
contract identity. Store each field comparison, pre-load/independent guard
result, and both `residency_changed` and `vram_envelope_exceeded` reason evidence
when relevant, plus the final precedence decision. The latter reason records
SUSPECTED competing load, not a proven environment cause. Whole-GPU memory is
never substituted for an Ollama residency field or an exit-1 trigger.
Keep per-run data immutable; append analyses and guard/invalid reasons.
Local scratch artifacts need a retained owner copy and SHA-256 manifest;
gitignored paths alone are not durable evidence. Publish safe summaries and
artifact hashes without credentials or unrelated process command lines.

## 8. Scope, prior art, and unresolved claims

Results apply only to this machine, recorded approximately 75 W draw profile
and AC/mode condition (**configured power limit unavailable**),
temperature envelope, version and workload. Longer-load behavior, warm streaming
chunk stability, battery/other plans and concurrency on 6 GB remain UNVERIFIED.
Controlled PASS says nothing about uncontrolled desktops. The earlier 32% dip
remains unexplained; do not relabel it a thermal or power cause without evidence.
The memory-bandwidth explanation is an inference, not a demonstrated mechanism.
Foreign CUDA detection, CPU/power-budget coupling, VRAM-envelope sensitivity,
the between-session level shift, cached-count values/semantics and fine slowdown
knobs remain UNVERIFIED. Heat/cool observations extend only to a 90 s load and
one cooldown; the full registered workload may run longer.
Whether Ollama's reported split/size detects silent partial offload with
unchanged reported fields is also **UNVERIFIED**; no tolerance is calibrated.

Ollama wraps the llama.cpp backend (see its
[v0.35.1 backend listing](https://github.com/ollama/ollama/blob/v0.35.1/README.md)).
These measurements are not vLLM evidence. vLLM remains **parser-only**, using a
recorded `/metrics` fixture; exact fixture/version/hash must be bound before a
later parser task. No live vLLM version is pinned or claimed here. OpenTelemetry
GenAI server metrics are treated as Development per the owner finding; no
semantic-convention release is adopted in v1. A compatible release/schema is
**UNVERIFIED**. Future pinning must use
[semantic-conventions-genai tags](https://github.com/open-telemetry/semantic-conventions-genai/tags),
not invent a pin from the core semantic-conventions release. The
[old metrics page](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-metrics/)
now points to that separate repository.

Primary-source desk check, 2026-10-16; no products installed or exercised:

| Tool | Verified overlap | Same complete flow? |
|---|---|---|
| Promptfoo | [Latency assertion](https://www.promptfoo.dev/docs/configuration/expected-outputs/deterministic/#latency) rejects calls over a millisecond threshold and requires disabling its response cache; [CI integration](https://www.promptfoo.dev/docs/integrations/ci-cd/) shows build-failing evaluation checks | Latency gating in CI already exists. Human promotion with pinned server-duration baselines and hardware-condition evidence in one audited case flow was **not established by these pages; UNVERIFIED**, not claimed absent. |
| LangSmith | [Annotation queues](https://docs.langchain.com/langsmith/annotation-queues) support human review and adding reviewed runs to datasets; [evaluation types](https://docs.langchain.com/langsmith/evaluation-types) describe regression tests and turning production logs into datasets | Closely overlaps trace→review→dataset→regression. Built-in server decode-throughput gating with Ledger's exact condition/exit semantics is **UNVERIFIED**; custom evaluators may supply it. |
| NVIDIA GenAI-Perf | [Metrics documentation](https://docs.nvidia.com/deeplearning/triton-inference-server/archives/triton-inference-server-2510/user-guide/docs/perf_analyzer/genai-perf/README.html) reports timing and benchmark-wide throughput | Performance benchmarking is established. Its benchmark-wide throughput is not this per-request server decode rate. An integrated human case-promotion/audit gate was **not established; UNVERIFIED**. |

No exhaustive novelty claim. Proposed value: bring a machine-qualified,
version-pinned performance contract through Ledger's existing review and audit
workflow. Whether that is useful or distinctive awaits L8/L9/L10 and owner use.

## 9. Decisions for the owner

Review the unchanged 5% allowance; 10/5/20 run budgets and new session structure;
3% session-spread/offset AMBER; aggregate workload case; unique
prompt/cache policy; 3 GiB/40°C/70°C bounds; 90 s and empirical stabilization
rule; readable power settings and record-only draw; pre-load VRAM/load/coverage
bounds and CUDA blind spot; Ollama-only expected residency and separate whole-GPU
memory suspicion intervals/per-dose bindings; unbound sensitivity candidates;
and report-only prefill
construction/cache calibration. Secondary
latency is intentionally report-only until calibrated. These are proposals,
not discovered constants. The new script's guard observability, alternative
load bindings and exact model exports must be verified before execution.

- **Residency verdict — OWNER DECISION (2026-10-16):** `residency_changed` is
  whole-run **exit 1**, triggered only by a readable mismatch in Ollama's own
  processor split and/or reported model size versus the frozen expected values.
  Approved text = commit `5892565`.
- **Before L8:** decide whether to investigate the unexplained exploratory
  **+5.7%** between-session shift (59.77 versus 63.19 tok/s; causes unknown)
  before L8. This document does **not** pre-judge that choice. Existing spread
  **>3%** still blocks B promotion; no normalization/rebaseline is authorized.

**STOP after writing this document and ADR-022. Owner review, explicit approval,
and a recorded PROPOSED commit precede any script execution or measurement.**
