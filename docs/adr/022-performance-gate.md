# ADR-022: Performance contracts in the case promotion and regression flow

Status: **APPROVED** — 2026-10-16; approved text = commit 5892565. Not implemented.

Experiment: [Run 8A performance pre-registration](../results/perf-gate-preregistration.md).
Repository inspected: `5f0688cc13feb37dd9adc837398b3f374dbaa47a`.
No L8/L9/L10 measurement, feature code, schema migration or commit is part of
this document-writing run.

## Amendments after exploratory guard probe (2026-10-16)

Owner source: `scratchpad/guard-probe-20261016-230001/` and
`scratchpad/perf-guard-probe.ps1`. **One unregistered exploratory run/session;
not L8/L9/L10 evidence.** See the pre-registration's retained v1 rows and active
v2 rows for the complete numerical history; status stays PROPOSED.

- Split L9 into residency-eligible gross offload controls (24/16/8; omit 0),
  unbound 8B positive control, and unbound fine sensitivity; 70–86% exploratory
  losses do not test 5–10% sensitivity. Preserve the 10% target and 15% miss/kill.
  Withdraw the old mild-loss prediction/contention schedule; untested sensitivity
  is INCOMPLETE, not a gross-detection PASS or an already-fired kill.
- Replace complete-load-observability claims with engine/allowlist, VRAM and
  settled-idle checks; retain the 5% engine threshold and disclose the foreign
  CUDA blind spot because known Ollama compute was not seen in seven samples.
- Replace the unreadable configured 75 W limit with readable default/max 60/75 W,
  recorded mode and proposed 70–77 W median draw profile; record CPU utilization
  and leave boost/CPU-budget coupling UNVERIFIED.
- Replace GPU gap ≤1 s with ≤2 s plus a 1% delayed-interval time budget, motivated
  by the 1.69 s exploratory maximum; host gap ≤3 s stays. This explicitly relaxes
  an observability bound, not any performance target/kill.
- Retain 3 GiB and 40°C/70°C bounds; add the owner app-closing checklist because
  the ordinary desktop had 2.76 GiB. Ninety-second heat and one cooldown do not
  validate longer workloads or revised VRAM/idle guards.
- Add five-session L8/L10 designs, separate session spread/offset and >3% AMBER
  before baseline trust; do not widen the 5% allowance to hide the unexplained
  +5.7% exploratory level shift. Preserve original CV/false-block kills.
- Add hashed report-only `perf-prefill-v1`, num_predict=40, five unique long
  prompts, cached-token subtraction and an explicit calibration plan. Cached
  count values/semantics and a latency threshold remain UNVERIFIED/unset.
- Update evidence, execution and adoption prerequisites to cover these limits;
  a qualified guard exception or sensitivity binding needs a new owner-reviewed
  registration, not a silent implementation choice. No measurements authorized.

### Amendment 2 — outcome-dependent guards removed

Earlier amendment bullets remain as history; this list and the revised rules
supersede their draw/resident-memory validity bounds. Targets and kill
thresholds stay unchanged; L8/L9/L10 remain NOT MEASURED.

- Remove 70–77 W draw from guards; retain power/idle-active profiles as
  RECORD-ONLY evidence. Any future power guard needs registered exogeneity.
- Retain 400–900 MiB only for the unloaded/pre-load exogenous VRAM check;
  withdraw loaded 3,900–4,900 MiB as an exit-2 envelope. Bind expected loaded
  residency from L8 with B using the predeclared comparison construction.
- Add whole-run `residency_changed` → exit 1 regardless of speed/2-of-3;
  unreadable/unbound residency remains exit 2. Store expected versus observed
  residency with contract identity, checkpoints and mismatch reasons.
- Bind L9's per-dose expected residency before runs; compare against the dose,
  not the default. Residency-only failure does not prove decode detection.
- State the exogenous-guard principle and UNVERIFIED risk of post-load foreign
  VRAM allocation/undetected offload; existing competing-load checks remain
  the only in-run exogenous signals for that cause.
- Add owner decisions: accept reviewer-recommended exit 1 or explicitly amend
  to exit 2; decide whether to investigate the unexplained +5.7% shift before
  L8, without prejudging it. No workload hashes, targets or kills are changed.

### Amendment 3 — separate Ollama residency from whole-GPU allocation

Earlier amendment lists remain auditable. This follow-up to owner commit
`56b5270` changes classification only; status stays PROPOSED, L8/L9/L10 stay
NOT MEASURED, and targets, kills, hashes and prompt text stay unchanged.

- Restrict `residency_changed` to readable mismatches in `ollama ps` processor
  split/reported model size against frozen expected fields, never whole-GPU memory.
- With matching Ollama fields, an out-of-interval loaded `memory.used` is
  SUSPECTED competing load, `vram_envelope_exceeded`/exit 2, not exit 1.
- If both differ, use exit 1 only with a passed pre-load VRAM baseline and no
  failed independent competing-load/validity guard; otherwise exit 2. Unreadable
  required Ollama fields still give exit 2. Memory alone cannot trigger regression.
- Separate L10 false-block/infra accounting and L9 per-dose Ollama bindings
  from its memory suspicion interval; retain both timestamped evidence streams
  and classification/precedence in the implementation contract.
- Whether Ollama's split/size exposes silent partial offload with unchanged
  reported fields is **UNVERIFIED**. No calibrated tolerance is invented.

## Context

Ledger currently scores trace quality, proposes failed cases, requires a human
to supply expected behavior before promotion, freezes promoted cases for a
regression run, and records review decisions in an audit log. Relevant code is
`src/ledger/cases.py`, `src/ledger/api/regressions.py`,
`src/ledger/api/eval_runs.py`, `src/ledger/gate.py`, and `src/ledger/cli.py`.
[ADR-018](018-flake-policy.md) defines majority attempts,
[ADR-019](019-exit-code-contract.md) defines exit codes, and
[ADR-020](020-pin-replay-scorer-version.md) pins scorer versions in run snapshots.

The owner wants the same reviewable contract for serving regressions. His
exploratory native-Ollama probe showed stable warm decode in controlled conditions
but an unexplained earlier dip. Output length changed between requests, GPU
power draw clustered near 75 W (configured limit is unreadable), and cold/idle
prompt evaluation differed from warm
behavior. These findings justify measuring noise and conditions before enabling
a gate; they do not establish L8 noise, L9 sensitivity or L10 false-block rate.
The later exploratory guard probe found 63.19 tok/s (within-session CV 0.27%)
versus 59.77 earlier (+5.7%). Different prompts/RAM/app state confound that
comparison; its cause is UNEXPLAINED. The fixed prompt manifest matters: one
same-session long-context comparison was about 5.5% slower in decode.

## Proposed decision

### Measurement contract

Use the native Windows Ollama `/api/generate` server's decode counters and
durations as the primary metric: `eval_count * 1e9 / eval_duration` tokens/s.
The formula comes from the
[v0.35.1 API documentation](https://github.com/ollama/ollama/blob/v0.35.1/docs/api.md).
Client first-chunk time and server prompt-eval time are separate secondary
metrics, collected on streaming requests after a wake/thermal pre-roll.
A chunk is a transport observation, not necessarily a token. Secondary
metrics are report-only in v1; latency merge blocking needs its own validated,
pre-registered threshold. Cold load, thermal ramp and first-after-idle observations
remain separate from steady-state scoring.

Add a separate **report-only `perf-prefill-v1`** arm: unique ID and instruction,
then the fixed scheduler paragraph repeated 90 times, num_predict=40, five
fresh requests after empirical warm-up. Its exact construction/hash is in the
pre-registration. Rate is
`(prompt_eval_count - prompt_eval_cached_count) * 1e9 / prompt_eval_duration`.
The owner saw the field name but did not log cached values: runtime subtraction
semantics remain UNVERIFIED until fresh/exact-repeat raw records establish
them. Fully cached input has no fresh-token rate; missing/invalid cached count
cannot be replaced with zero. Never mix its long-context decode or prefill
timings with the short decode workload or treat its results as a gate. First
calibrate counters, cache behavior, streaming and within/between-session noise;
then register any prefill threshold and validation before it could block merges.

Pin the server and client version, full model digest, ctx, workload hash,
effective generation settings, sampler/backend configuration, condition
manifest and measurement implementation version. Use the pre-registration's
36 unique prompts, seed 1, temperature 0, num_predict 400, explicit keep_alive
10m, and concurrency 1. Do not compare new weights hidden behind a stable model
name, or a changed workload, against an old baseline. A deliberate intervention
in L9 gets its own explicit candidate identity and cannot leak into L8/L10.

### Case, promotion, replay and audit

Treat the complete pinned workload as one performance case. A candidate must
carry raw artifact references/hashes, conditions and validity reasons, observed
rates, and a draft contract. A low rate without valid conditions is not a
performance failure candidate. An authorized reviewer must explicitly confirm
the expected serving behavior and promote it; thresholds are not inferred
silently from whatever result just arrived.

After valid multi-session L8 acceptance, the reviewer can promote the baseline obtained by the
registered formula: B is the median of 30 L8 attempt rates. The performance
contract is an attempt aggregate of at least 95% of B, with k=3/min_passes=2.
Promotion records reviewer identity, reason, baseline artifacts, allowance,
metric direction/unit, workload and configuration hashes. These values must
be immutable in each run snapshot, following ADR-020's scorer-version rule.
Changing any pin or allowance requires a new reviewed contract/version; never
rebaseline automatically after a failing candidate run.

Freeze expected **Ollama** residency with B: its `ollama ps` processor split and
reported model size. Separately freeze a whole-GPU `memory.used` suspicion
interval using the pre-registration's unchanged L8-derived construction; it
is not an Ollama residency field or regression bound. The exploratory
100% GPU/about 4,414 MiB/3.9 GB is not yet a registered value.
Proposed interval construction takes the
minimum/maximum of comparable loaded observations from all valid L8 runs; split
and size must be consistent or B promotion is AMBER. No candidate-driven
tolerance expansion. Construction/sampling sensitivity and normal VRAM
variation are UNVERIFIED and require review before L8.

L8 uses five sessions × two independent runs, spanning at least three days;
L10 uses five later sessions × four runs. Session timing/reboots/app changes
follow the pre-registration. Report within-session CV separately from pooled
CV and session medians. Spread `(max-min)/median` **>3%** is AMBER; L10 also
warns when a session median differs from fixed B by **>3%**. These warnings
block baseline promotion/feature enablement, not individual valid scores.
Existing kill thresholds outrank AMBER. No current-session normalization,
automatic rebaseline or speed-based removal of false blocks. If the baseline
cannot be trusted across sessions, STOP for owner review and a new registration.
The 3% bound leaves 2 percentage points below the 5% allowance; adequacy is
UNVERIFIED, not a causal explanation of the exploratory shift.

Replay re-invokes the real server on the pinned workload; it does not reuse a
stored duration as if new inference occurred. Evidence ingestion and evaluation
must retain the raw timings and units even if a future adapter represents
pass/fail as a bounded Ledger score. A ratio above one must not lose its raw
value through score clamping, and no LLM judge is needed for timing arithmetic.
Pin the measurement algorithm separately from the model identity.

Use the same conceptual pending/promoted/discarded decisions, project/key scope,
audit trail and frozen-run model as quality cases. Proposed performance audit
events must additionally identify contract promotion, evidence import, condition
invalidation, and final decision, with artifact hashes and approval provenance.
Local logs alone do not supply Ledger audit guarantees.

### Conditions and exit codes

The pre-registration defines the bounds and reasons: AC/power scheme, RAM,
competing GPU activity, starting/maximum temperature, telemetry coverage,
power/thermal reason bits, effective pins, and stable empirical warm-up. Keep
the **3 GiB** floor with the owner app-closing checklist and **40°C/70°C** bounds.
Guards must be properties of the environment or of the contract, never
functions of the measured speed or its direct consequences;
`residency_changed` is a contract violation, not an environment failure.
Use observable non-Ollama engine activity (>5% for two 1 s samples), frozen
process identities, the proposed **400–900 MiB unloaded/pre-load** VRAM envelope
and settled-idle utilization checks. Whole-GPU memory is not an Ollama
residency field: `memory.used` outside its frozen interval with
matching Ollama fields is a SUSPECTED competing-load signal, exit 2 with reason
`vram_envelope_exceeded`. Evaluate it jointly with Ollama's own fields under
the ordering below; it cannot by itself produce `residency_changed`. Sensitivity
of the extra signals is UNVERIFIED; GPU process presence under WDDM is not load.

GPU samples remain 250 ms, but amended coverage permits a **2 s** maximum gap
and at most **1%** of monitored time in intervals >1 s; host guards remain 1 s
with a 3 s maximum gap. Record host CPU utilization without inventing a CPU
threshold. Default/max power limits 60/75 W, recorded performance mode and the
explicit N/A configured cap are retained as settings/provenance; no configured
75 W value is asserted. **Power draw is RECORD-ONLY**, including idle/active
profiles; the former 70–77 W range cannot invalidate a run or cause exit 2.
Unavailable draw is recorded as N/A, not a validity failure; mandatory telemetry
coverage applies to timestamps and guard/residency channels, not draw availability.
Boost/CPU-budget dependence remains UNVERIFIED. A future power guard needs a
new registered justification that it is exogenous, not a workload consequence.

Allow idle bit **0x1 with no request in flight even in P0**, expected idle P8
transitions, zero mask, and generation SW power-cap bit **0x4**. Pin observed
memory clock **8,201 MHz**, not the 8,001 MHz reported max field. Readable raw
bits/phase alignment and per-dose residency bindings still need script validation.

Foreign CUDA compute detection is **UNVERIFIED**: Windows counters missed known
Ollama compute in seven samples, `pmon` was unusable, and benign GPU contexts
had memory N/A. Mandatory observable signals that fail are infrastructure
errors. Their successful collection is not proof of comprehensive CUDA load
exclusion. Before enablement, demonstrate detection of known foreign CUDA work
or have the owner explicitly accept qualified guard coverage in a new reviewed
registration. The agent cannot silently waive that prerequisite.
Malformed measurements, OOM or timeout are
infrastructure failures. Never classify them as a measured slowdown.

For post-freeze replay, use this whole-run ordering:

1. A failed pre-load VRAM baseline, independent competing-load or other validity
   guard, unbound required contract, or unreadable required evidence (including
   `ollama ps`) returns **exit 2**, never an assumed residency match.
2. Otherwise **only a readable mismatch in Ollama's own `ollama ps` processor
   split and/or reported model size** produces whole-run REGRESSION,
   **`residency_changed`/exit 1**, regardless of speed or 2-of-3. If whole-GPU
   memory is also out of interval, this remains exit 1 because the pre-load
   baseline and independent competing-load/validity checks passed. Retain the
   memory excursion as suspicion evidence; it is not a second independent
   guard failure that overrides this Ollama-based outcome.
3. Otherwise, with Ollama fields matching throughout, any loaded whole-GPU
   `memory.used` excursion produces **`vram_envelope_exceeded`/exit 2** for
   SUSPECTED competing load, never exit 1, even if the measured decode was slow.
4. Only if both checks pass apply the unchanged 2-of-3 decode decision.

Whole-GPU memory alone can never trigger `residency_changed` or convert a run
to regression. Record all available speed decisions and every comparison.

Residual risk: foreign allocation **after load** can cause silent offload that
the clean pre-load envelope cannot reveal. Independent competing-load coverage
is UNVERIFIED; whole-GPU memory adds suspicion, not proof of that cause. Follow
the joint ordering above, not a residency diagnosis from memory allocation.
Reduced draw alone still cannot produce exit 2. Whether `ollama ps` split/size
is sensitive enough to detect silent partial offload **without changing those
reported fields** is **UNVERIFIED**; no calibrated tolerance is introduced.

| Outcome | Exit | Proposed meaning |
|---|---|---|
| Pass | 0 | Complete, valid nonempty workload; Ollama split/size match and the memory suspicion check passes throughout; at least two of three decode attempts meet the contract |
| Regression | 1 | Passed pre-load and independent validity/competing-load checks with a readable Ollama split/size mismatch (`residency_changed`), even if whole-GPU memory is out of interval; otherwise a valid 2-of-3 decode failure |
| Infrastructure | 2 | Failed independent guard, unreadable/incomplete required evidence or unbound contract; also `vram_envelope_exceeded` for loaded whole-GPU memory outside its interval with Ollama fields matching, never a memory-only regression |

Validate **all** performance conditions before persisting a decided performance
verdict. If an AC loss or other global failure is discovered after two bad
attempts, the run is invalid, not an already-finalized performance regression.
All three attempts are collected; measured speed alone is never a validity
guard. Preserve invalid records with reasons rather than silently retrying them.

This scopes ADR-019 without rewriting it: its exit-1-over-exit-2 precedence
applies to independently valid confirmed case failures. When global conditions
fail, no performance attempt from that run establishes a valid failure. v1
performance runs use a separate suite/project from quality runs, so a global
performance invalidation cannot accidentally relabel a confirmed quality
regression. If a later composite CI job combines both, a valid quality regression
still exits 1; each component verdict must remain visible. Mixed-suite semantics
require a separate reviewed design. Empty quality suites currently pass;
empty performance suites must error, so v1 must not borrow that behavior blindly.

### Implementation boundary — future work, not present capability

The current repo recognizes four quality scorers only. `AttemptResult` in
`api/eval_runs.py` accepts answer/tool fields but no performance evidence, and
the CLI copies a fixed list of result fields. It does not currently preserve
server timing/condition data. Its decided-run behavior also needs care for
late invalidation. Merely adding a scorer name would not implement this ADR.
Evidence ingestion must store **expected-versus-observed Ollama processor
split/reported model size**, separate whole-GPU `memory.used` observations and
their suspicion interval, with raw values, timestamps, phase/checkpoint
alignment and baseline/per-dose contract identity. Store individual comparison
and independent guard results, both reason signals when present, and the final
precedence decision. Persist `residency_changed` (Ollama-only exit 1) separately
from `vram_envelope_exceeded` (memory-only suspicion/exit 2), attempt scores and
other environment failures; the existing APIs do not yet do so.

Future work must explicitly design evidence ingestion and validation, contract
storage and snapshot identity, whole-run condition handling, review display and
audit coverage, workload replay, CLI reporting, and the nonempty performance
suite requirement. A measurement-only L9/L10 script may evaluate the proposed
rule, but must identify that result as rule validation, not verification of a
shipping Ledger path. End-to-end case/promotion/audit/exit integration will
require separate tests and authorization. No owner module or frozen/review
test is changed by this ADR or by Run 8A.

### Execution and adoption gates

The [pre-registration](../results/perf-gate-preregistration.md) is authoritative
for exact formulas, pins, targets, predictions, sample sizes and stop rules:

- **L8 first:** five sessions × two unchanged-server runs, cold-to-hot telemetry;
  preserve pooled run/attempt CV target ≤1% and kill >3%. Add >3% session-spread
  AMBER before B promotion. Within-session prediction 0.2–1% remains plausible;
  pooled/session behavior is UNVERIFIED, with AMBER risk from the exploratory shift.
- **L9 gross controls:** `num_gpu=24/16/8` is honored with graded residency in
  owner exploratory evidence, consistent with the option in the
  [tagged API types](https://github.com/ollama/ollama/blob/v0.35.1/api/types.go).
  Treat it as one residency-eligible gross arm, reporting achieved losses;
  0 is omitted, not claimed distinguishable from 8. Bind per-dose expected
  `ollama ps` split/size, a separate memory suspicion interval, and memory-clock
  settings before runs; compare Ollama fields to that bound dose, not the
  default residency. Per-dose whole-GPU memory is evidence/an exit-2 suspicion
  signal, never a regression trigger. Apply the same both-differ precedence.
  Draw stays record-only. A residency-only exit 1
  cannot satisfy L9 decode detection: report the 2-of-3 speed decision separately.
  The 8B swap stays an unbound
  positive control. At achieved loss ≥15%, catching <4/5 still kills.
- **L9 sensitivity:** keep the ≤10% smallest loss caught ≥4/5 target, including
  an eligible tested loss in (5%,10%]. **No candidate is bound.** KV-cache type,
  flash attention, num_batch and other server settings need a separately
  approved owner-run exploratory effect-size check; their effects here are
  UNVERIFIED. Register actual doses before validation. Predict INCOMPLETE unless
  a mild repeatable candidate is found. An untested arm is not a fired kill;
  no viable graded candidate after registered testing retains that kill.
  Gross-control success never satisfies the sensitivity target.
- **L10:** five later sessions × four unchanged-server runs, original frozen B;
  preserve target at most one false block and kill five or more. Add session
  spread/absolute-B-offset >3% AMBER without erasing false blocks. Cross-session
  0–1/20 is UNVERIFIED, not established by low within-session CV. Report intervals
  and invalid runs; twenty runs do not prove a population rate ≤5%.
- **Prefill:** report-only, separate workload and provenance; no threshold or
  inclusion in decode acceptance. Calibration and a new registration precede gating.

There is no owner-run measurement authorization yet. First review and approve
both PROPOSED documents; bind/hash and separately review the eventual scripts
and any unresolved candidate settings; then commit those PROPOSED inputs before
the owner executes them in PowerShell. No Groq, paid service, Nexus application
change, push or history rewrite is involved. Failed/amber results require an
owner decision and new registration, not changing the observed row.
The exploratory probe does not approve a further probe, L8/L9/L10, or feature
enablement. CUDA guard qualification, pre-load VRAM and expected/per-dose
residency bindings, cached-count semantics
and sensitivity candidates remain explicit open prerequisites, not implementation
defaults. Record session, CPU, memory, power availability and cache provenance
with every number and aggregate.
Retain idle/active draw as record-only evidence. L10 residency false blocks
include only valid **Ollama split/size-based** `residency_changed` outcomes,
alongside decode false blocks. `vram_envelope_exceeded` belongs in exit 2 and
makes the 20-valid-run target INCOMPLETE; it never counts as a false block.
Keep all scheduled outcomes, both signals and applied precedence visible.

## Alternatives and tradeoffs

- Gate client total wall time: closer to some user experiences, but confounded
  by changing output lengths, load time, transport and desktop scheduling.
  Retain it as a diagnostic rather than replacing server decode rate.
- Gate first chunk now: requested serving behavior, but its warm stability is
  UNVERIFIED. Establish it first; label the observation accurately.
- Reuse one prompt: offers a simple repeat, but the pilot demonstrated prompt
  cache hits. v1 instead fixes unique prompt identities and resets between runs;
  shared-template caching is still recorded and disclosed.
- Run vLLM for the real benchmark: unavailable as measured evidence here.
  Keep vLLM parser-only with a recorded `/metrics` fixture and later fixture
  identity; no vLLM version or live behavior is verified by an Ollama result.
- Adopt OpenTelemetry GenAI metrics as a stable schema: premature for this v1.
  Server conventions are treated as Development and the compatible tag is
  UNVERIFIED. Future pins must come from
  [semantic-conventions-genai](https://github.com/open-telemetry/semantic-conventions-genai/tags),
  not the core repository's release number.

The extra warm-up, telemetry and conditions increase owner effort and may yield
exit 2 often. A controlled pass only supports this machine, observed power profile, thermal
envelope and workload. It does not establish production realism, cross-hardware
portability, behavior on battery, or detection of per-prompt regressions that
cancel in the aggregate. The unexplained interactive slowdown remains open.

## Prior art and claim boundary

[Promptfoo latency assertions](https://www.promptfoo.dev/docs/configuration/expected-outputs/deterministic/#latency)
and [CI integration](https://www.promptfoo.dev/docs/integrations/ci-cd/)
already cover latency thresholds and build failure. [LangSmith annotation
queues](https://docs.langchain.com/langsmith/annotation-queues) connect reviewed
traces to datasets, and its [evaluation documentation](https://docs.langchain.com/langsmith/evaluation-types)
describes regression evaluation. [NVIDIA GenAI-Perf](https://docs.nvidia.com/deeplearning/triton-inference-server/archives/triton-inference-server-2510/user-guide/docs/perf_analyzer/genai-perf/README.html)
already benchmarks serving performance. See the pre-registration's comparison
table for verified overlap and gaps marked UNVERIFIED. No claim that latency
gates, trace review, or performance benchmarking are novel; the usefulness of
Ledger's particular condition-qualified promotion/audit integration remains
to be established.

## Review and acceptance

Owner decisions: allowance and noise budgets; conditions/telemetry limits;
sample sizes and warm-up cost; aggregate workload versus per-prompt cases;
secondary timing being report-only; and deferred mixed-suite semantics.
Also decide whether to accept reviewer-recommended whole-run
**`residency_changed` → exit 1** (the current PROPOSED rule) or explicitly amend
it to exit 2. Review Ollama-only expected residency and the separately frozen
whole-GPU memory suspicion construction; no new tolerance is calibrated.
Separately decide whether to investigate the unexplained exploratory **+5.7%**
session shift (59.77 versus 63.19 tok/s; causes unknown) **before L8**. This ADR
does not pre-judge that choice; existing spread >3% still blocks B promotion.
Accepting this ADR is not permission to run measurements or change protected
modules. Adoption requires valid L8/L9/L10 evidence, reviewed implementation
design, and separate end-to-end verification. Status remains **PROPOSED**.

**STOP: the two documents are the complete Task 1 deliverable. Await owner
review before implementation, committing, or measurement.**

## Linux platform (2026-11-21, Run 9 5B; mirrors Amendment 5)

The measurement platform is now the owner's Ubuntu 26.04 partition, registered by
`docs/results/perf-gate-amendment-5-linux.md` (approval `192c251`). The Windows
statements above (`:113`, `:209`, `:231`, `:234`, `:360`) are history for this
platform; their values stay in `PerfContract.windows()` with an unchanged
identity, so retained Windows snapshots still load. What changed in the build:

- Contract: kernel, driver module, Ollama 0.40.16, judge digest `814d45e7…`,
  power identity (AC, `balanced` / `balanced-performance`, powerd inactive) in
  place of the power-scheme GUID; capture-pins adds model-store, server-settings
  and executable pins. Pre-load VRAM 0-64 MiB after a 2 s settle span; memory
  clock 8,001 MHz; enforced limit 60.00 W per sample.
- Reason mask: any bit outside `0x25` invalidates; SW thermal slowdown (`0x20`)
  invalidates inside decode windows only and is reported elsewhere.
- Channels: a long-lived Python host sampler (files and D-Bus, no process per
  sample) and a fourth channel, `nvidia-smi pmon`, for GPU process identity by
  control group and competing load. This is a qualified, incomplete load guard
  until the owner's O6 rehearsal shows detection (A5 4.9).
- Preflights: kernel, module string, timer and powerd inactive, power hash,
  executable and server-settings pins, compute-apps empty before load and
  Ollama-only after load and at the end.
- Owner procedure: `docs/runbooks/run9-linux-owner.md`.

Nothing in this section is measured. L8, L9 and L10 restart from zero on Linux.
