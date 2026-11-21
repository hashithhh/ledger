# Run 8C Gate 4c audit and verification

2026-10-19. HEAD `2d0942f`, branch `perf-gate-build`. Initial status contained
only `?? "Claude outputs/"`. No AGENTS.md found by `rg --files -g AGENTS.md`.
No staging, commit, history action, sampler, Ollama call or measurement.
L8/L9/L10 remain **NOT MEASURED**.

## Task 0: audit before code

Read the pre-registration/amendments, ADR-022, owner runbook, Gate 4, Gate 4b,
owner-gaps reports, then all seven requested modules and setup entry point in
that order. Historical reports describe earlier missing commands; owner-gaps
and current code supersede them. No blocking contradiction with Prompt A found.

Baseline full non-slow suite: **1303 passed, 7 deselected, 1 warning in 700.26 s**.
This exactly matches the supplied baseline. Source stayed unchanged until it finished.

### Absolute thresholds and sampler bias

Search used:
`rg -n -i 'tok/s|tokens/s|latency|rate|120 s|45 s|90 s|60 s' docs/results/perf-gate-preregistration.md`,
then inspected `perf_contract.py`, core `perf_gate.py`, `perf_experiments.py`
and the runner/protocol numbers.

There is **no absolute tok/s acceptance threshold**, no first-chunk/prefill
latency threshold, and no fixed absolute throughput baseline. B is explicitly
NOT the pilot's 59.77 tok/s (?5:480-484); it is the median of 30 same-campaign
L8 attempt rates. The gate retains 95% of B. Exploratory 59.77/63.19 tok/s,
58.99-60.13, 39.8/58.8, long-context rates, and gross-dose rates (?1, ?6)
are observations, never execution thresholds. A roughly 1.1% sampler tax
therefore does not bias an absolute throughput cutoff. Matching samplers
across L8/L9/L10 still matters; this does not establish absence of overhead.

Absolute **timing validity/design bounds** do exist (not speed gates):

| Bound | Source and derivation | Sampler-free probe dependence |
|---|---|---|
| Request wall time <=120 s | ?2:166-168, about ten times exploratory cold wall time | Yes, pilot-informed; its provenance does not establish sampler-on calibration |
| Warm-up >=90 s | ?4:417,441, twice pilot ~45 s heating span | Yes, pilot-informed; empirical CV/drift rule still required |
| Warm-up <=300 s /30 requests | ?4:423,443, bounded stabilization judgement | No measured calibration claimed |
| Scored span >45 s | ?4:427 and449-452, exceeds pilot heating span | Yes, pilot-informed workload-validity minimum |
| Idle diagnostic 60 s; idle check10 s; settle2 s; clock edges1 s | ?4:355-359,406-408,431 | Idle/clock allowances motivated by exploratory subsecond lag; 60 s is prescribed diagnostic duration |
| GPU 0.25 s /host1 s; max gaps2/3 s; GPU delayed interval1 s with1% budget | ?4:323-324 | Coverage amendment uses owner probe max1.69 s; not a sampler-free throughput cutoff |
| Session separation >=4 h; >=3 calendar days | ?5:572-579 | Sampling-design judgements, no rate calibration |

Other registered rate-valued bounds are percentages or event proportions:
L8 CV <=1% /kill >3%, prefill warm-up CV <=5%, detection >=4/5, and L10
false blocks <=1/20 /kill >=5/20. The L8 budget was motivated by pilot CV0.22%;
the prefill rule by uncorrected probe times0.592/0.592/0.593s without cached
counts; detection and false-block counts are design/utility choices (?6).
Engine/idle utilization >5% twice is an absolute utilization guard (?4),
motivated by idle1.4%, not a tok/s floor. These percentages do not admit a
mechanical1.1% overhead correction. Timing bounds remain frozen.

### Numeric parameters at audited HEAD

Paths in this table are under `src/ledger/`; line numbers refer to **2d0942f**,
so later additions can shift lines. Section/line citations refer to the frozen
pre-registration. Numeric schema/version labels, indices, unit conversions
(ns/s, percent, KiB/GiB), hash lengths and pure zero/positive readability checks
are representation/arithmetic, not tunable runner parameters.

| Parameter | Value | Source at HEAD | Classification / registration |
|---|---|---|---|
| `min_ram_gib` | `3.0` | `perf_contract.py:94` | Registered ?4:317 |
| `max_start_temperature_c` | `40.0` | `perf_contract.py:95` | Registered ?4:318 |
| `max_temperature_c` | `70.0` | `perf_contract.py:96` | Registered ?4:319 |
| `preload_memory_min_mib` | `400` | `perf_contract.py:97` | Registered ?4:321 |
| `preload_memory_max_mib` | `900` | `perf_contract.py:98` | Registered ?4:321 |
| `memory_clock_mhz` | `8201` | `perf_contract.py:99` | Registered ?4:399-407 |
| `gpu_period_s` | `0.25` | `perf_contract.py:100` | Registered ?4:323 |
| `host_period_s` | `1.0` | `perf_contract.py:101` | Registered ?4:323 |
| `max_gpu_gap_s` | `2.0` | `perf_contract.py:102` | Registered ?4:324 |
| `max_host_gap_s` | `3.0` | `perf_contract.py:103` | Registered ?4:324 |
| `delayed_gpu_gap_s` | `1.0` | `perf_contract.py:104` | Registered ?4:324 |
| `max_delayed_gpu_fraction` | `0.01` | `perf_contract.py:105` | Registered ?4:324 |
| `busy_threshold_pct` | `5.0` | `perf_contract.py:106` | Registered ?4:337,357 |
| `busy_consecutive_samples` | `2` | `perf_contract.py:107` | Registered ?4:337,357 |
| `idle_check_s` | `10.0` | `perf_contract.py:108` | Registered ?4:355 |
| `idle_settle_s` | `2.0` | `perf_contract.py:109` | Registered ?4:356 |
| `clock_edge_exclusion_s` | `1.0` | `perf_contract.py:110` | Registered ?4:406 |
| `warmup_min_s` | `90.0` | `perf_contract.py:111` | Registered ?4:417 |
| `warmup_min_requests` | `6` | `perf_contract.py:112` | Registered ?4:417 |
| `warmup_window_requests` | `3` | `perf_contract.py:113` | Registered ?4:419-420 |
| `warmup_max_requests` | `30` | `perf_contract.py:114` | Registered ?4:423 |
| `warmup_max_s` | `300.0` | `perf_contract.py:115` | Registered ?4:423 |
| `warmup_cv_max_pct` | `1.0` | `perf_contract.py:116` | Registered ?4:420 |
| `warmup_mean_drift_max_pct` | `1.0` | `perf_contract.py:117` | Registered ?4:421 |
| `warmup_temperature_drift_max_c` | `2.0` | `perf_contract.py:118` | Registered ?4:422 |
| `request_timeout_s` | `120.0` | `perf_contract.py:119` | Registered ?2:166-168 |
| `scored_min_s_exclusive` | `45.0` | `perf_contract.py:120` | Registered ?4:427 |
| `prefill_num_predict` | `40` | `perf_contract.py:156` | Registered ?3:254 |
| `num_ctx` | `8192` | `perf_contract.py:161` | Registered ?3:190 |
| `seed` | `1` | `perf_contract.py:162` | Registered ?3:191 |
| `temperature` | `0.0` | `perf_contract.py:163` | Registered ?3:191 |
| `num_predict` | `400` | `perf_contract.py:164` | Registered ?3:191 |
| `num_gpu` | `-1` | `perf_contract.py:165` | Registered ?3:191 |
| `concurrency` | `1` | `perf_contract.py:169` | Registered ?3:193 |
| `gpu_memory_mib` | `6141` | `perf_contract.py:172` | Registered ?4:320 |
| `power_default_limit_w` | `60.0` | `perf_contract.py:173` | Registered ?4:320 |
| `power_max_limit_w` | `75.0` | `perf_contract.py:174` | Registered ?4:320 |

| `keep_alive` | 10m | `perf_contract.py:166` | Registered ?3:192 |
| Ollama server/client, driver | 0.35.1 /0.35.1 /595.97 | `perf_contract.py:159-160,171` | Registered ?3:187, ?4:320 |
| Attempts /requests /min passes /baseline attempts /retention | 3 /12 /2 /30 /0.95 | `perf_gate.py:25-29` | Registered ?3:194, ?5:480-486 |
| Prefill paragraph repeat /measured /warm-up /CV window /CV limit | 90 /5 /10 /3 /5% | `perf_prefill_prompts.json`, `perf_prefill.py:34-35,121` | Registered ?3:264-287 |
| L8 sessions /runs per session | 5 /2 | `perf_evidence.py:44` | Registered ?5:572 |
| L8 CV target /kill; spread/offset AMBER | <=1% />3% />3% | `perf_experiments.py:39-40` | Registered ?5:591-605, ?6:628 |
| L10 sessions /slots /target /AMBER /kill | 5 /4 /<=1 /2-4 />=5 | `perf_experiments.py:41-42,461-469` | Registered ?5:573, ?6:631 |
| Calendar days /session gap /reboot /non-reboot | 3 /4h /2 /2 | `perf_experiments.py:43-44` | Registered ?5:574-576 |
| L9 pairs /rounds /catches | 5 /5 />=4 | `perf_experiments.py:45-46` | Registered ?6:669-675,694-703; order BC,CB,BC,CB,BC |
| L9 gross loss /sensitivity max /eligible band | >=15% /<=10% /(5%,10%] | `perf_experiments.py:47` | Registered ?6:629-630 |
| L9 adjacent separation /graded doses /control drift | >=2pp />=3 />3% | `perf_experiments.py:48-49` | Registered ?6:682-699 |
| Gross doses, severity order | 24,16,8 /1,2,3 | `perf_owner_setup.py:34,265` | Registered ?6:665,694 |
| Exact-binomial alpha | 0.05 (two-sided and one-sided95%) | `perf_experiments.py:390,410` | Registered ?6:650-652 |
| Binomial bisection iterations | 200 | `perf_experiments.py:400` | Unregistered numerical implementation precision |
| Post-score idle /diagnostic requests | 60s /3 | `perf_protocol.py:71,397` | Registered ?4:431-433 |
| Startup silence allowance | 15s | `perf_protocol.py:73`; `perf_loop.py:582,670`; `perf_owner_setup.py:208` | **Unregistered build parameter** |
| Cooling /unload-and-VRAM waits | 600s /30s | `perf_protocol.py:74-75` | **Unregistered build parameters** implementing ?4 step1 |
| Metadata HTTP /client version /hardware timeout | max_host_gap_s=3s | `perf_collector.py:435,492`; `perf_protocol.py:203,320,327`; `perf_owner_setup.py:192` | Timeout choice **unregistered**, even though reused value is registered coverage bound |
| Conditions capture timeout | 3s | `perf_telemetry.py:245` | **Unregistered build parameter** |
| Pin power-export timeout | 30s | `perf_owner_setup.py:81` | **Unregistered build parameter** |
| Watchdog/ready poll /cool poll /VRAM poll | 0.25s /0.25s /1s /0.25s | `perf_protocol.py:140,169,262,308` | Poll scheduling **unregistered**; derives registered periods |
| Residency thread target period | 1s | `perf_runners.py:243-249` | Registered ?5:516-519; implementation scheduling unregistered |
| GPU instance discovery grid | 5s | `perf_loop.py:48,129-130` | **Unregistered build parameter**; can miss short-lived engines |
| Host start-to-start pacing | 1s, sleep only positive remainder | `perf_loop.py:189-190` | Registered target cadence ?4:323; pacing implementation unregistered |
| Reader stop/wait/join; residency stop; watchdog join | 5s /10s /5s | `perf_loop.py:421,508`; `perf_protocol.py:410` | **Unregistered build parameters** |
| Smoke default duration /host check polling | 60s /host_period_s /4 | `perf_runners.py:782,785`; `perf_loop.py:692` | **Unregistered build parameters**, diagnostics only |
| Smoke minimum host samples /buffering discriminator | 2 /source gap <=2*GPU period | `perf_loop.py:640,541` | **Unregistered build parameters**, diagnostics only |
| Observation duration /memory margin /dose memory clock | Required owner values, no defaults | `perf_owner_setup.py:294-324` | Duration/margin **unregistered owner build inputs**; dose-clock binding allowed ?6:708 |
| Pre-load, loaded memory and residency | 400-900 MiB; loaded interval and split/size unbound until L8 | `perf_contract.py:97-98,185-186` | Registered ?4:321, ?5:499-509; no pilot loaded defaults |
| Fake-only time origins/schedule | 2026-11-02 09:00 UTC+05:30; origin1000+100000*session+microsecond%1000; boot-10min | `perf_runners.py:79-80,203-207`; `perf_fake.py:46` | Synthetic fixtures only, **not measurement parameters** |
| Fake-only scenario knobs | pass/regress0.9, event request5, RAM2.5GiB, idle45C, VRAM1000MiB; default fake60tok/s, injected0.8 | `perf_runners.py:82-96`; `perf_fake.py:84-107` | Invented correctness data, **not measured or registered bounds** |

The registered workload also pins the literal "about300 words" instruction
in measured/warm-up prompts (`perf_protocol.py:64,68`, ?3:229 and ?4:438),
36 unique measured prompts (3*12), no retries (collector artifact retries0,
?5:487), and the3 post-idle diagnostic requests (?4:431-433).

For completeness, numeric Scenario defaults in the **fake only** runner
(`perf_fake.py`, source at HEAD; not real measurement parameters) are:
`rate_tps=60.0` (line78), `rate_factor=1.0` (line79), `loaded_memory_mib=4400` (line82), `idle_memory_mib=630` (line83), `idle_temperature_c=34` (line84), `load_temperature_c=52` (line85), `free_ram_gib=4.5` (line86), `prefill_cached_count=0` (line95), `injected_factor=0.8` (line97), `injected_memory_mib=3250` (line99).
The virtual generator also uses synthetic30s cooling,0.2s request overhead,
2s cold overhead, three response chunks, fake prompt counts40/2000 and20ms
prompt duration; these are invented correctness data, not acceptance bounds.

### Existing liveness and reachability

`Telemetry.record()` at `perf_loop.py:722-732` stores channel failure,
started_at, last_sample_at and samples, for GPU, host and residency. It does
not store first_sample_after_s, max_receipt_gap_s, p95_period_s,
mean_period_s or tail_gap_s. Raw journal rows permit later reconstruction.
Smoke reports contain first/max/tail, but that does not populate real run artifacts.

`run_once` calls `capture_identity()` before unload or cold requests
(`perf_protocol.py:314`, `perf_collector.py:460-476`). Its first call is
`/api/version`, finite3s metadata timeout, error=>exit2. No new reachability
probe is needed. Existing error is machine-readable; clear owner refusal text
will identify reachability if its fake test reveals a presentation gap.

### Observed processes and journal estimate inputs

Read-only inspection of the first local owner host-smoke journal:
`scratchpad/run8c/smoke/host-smoke-20261019T120739811413Z/host-smoke.journal.jsonl`.
Observed all eight requested apps: `RadeonSoftware.exe`, `NVIDIA Share.exe`,
`Rainmeter.exe`, `NitroSense.exe`, `QuickPanel.exe`, `Claude.exe`,
`ChatGPT Classic.exe`, `WhatsApp.Root.exe` (case-insensitive matching).
No such journal is committed under tests/fixtures. These names are observed
on this machine, while future app-version executable names remain UNVERIFIED.
Do not deny AMD background services or generic CefSharp/WebView processes;
that could stop required controls or unrelated apps. Never deny Ollama/tray.

Read-only owner GPU smoke journal:
`scratchpad/perf-runs/gpu-smoke-20261019T111536396744Z/gpu-smoke.journal.jsonl`:
231 loop_line records including header, 40,825 bytes, mean176.732 bytes/record,
maximum267 bytes (header). A conservative512-byte GPU journal allowance will
be used; 62KiB per host sample uses the supplied ~62KB, rounded upward.
Committed fixture `tests/fixtures/perf/owner-20261016/nvidia-smi-query-with-util.csv`
has six data rows. Framed exactly as compact `JsonlJournal` loop_line records
using received_at123456789.123456 and LF, their byte sizes are
183,182,182,182,182,182. Thus512 exceeds both this fixture and the local
owner smoke maximum. GPU arithmetic is ceil(planned_seconds/0.25)*512,
plus one512-byte header per telemetry run; host is
ceil(planned_seconds/1.0)*63488. Refuse below2*(host+GPU). This is a conservative
capacity estimate, not a proven maximum for all output/NDJSON sizes.

Both estimates and the2x reserve are unregistered build parameters, not limits
on collected evidence or a registration change.

## Implementation and validation

Implemented Prompt A:

- Host rows add report-only input-idle seconds and foreground process name.
  One startup Add-Type, independent null-on-failure calls, unsigned32-bit
  subtraction, one existing Get-Process snapshot, no window titles. Fixed guard
  keys/HostSample remain unchanged; the parser accepts both old journal rows
  and the two optional diagnostic fields. Only raw details and metadata see
  activity; core evidence is byte-equivalent between fake active/quiet runs.
- `meta.owner_activity` separates warmup/scored request windows, including
  partial completed/failed request observations. It records min idle, detected
  input, foreground-name set and observation counts. No observations/nulls do
  not establish inactivity. It never changes validity, decisions or exits.
- `Telemetry.record()` adds all six requested fields for GPU, host and residency.
  End time freezes before child teardown; max/mean/p95 use successive receipt
  periods, with initial/tail gaps separate. P95 is inclusive linear interpolation;
  no period yields null, not zero. Residency receipts are capture completion.
- Real session construction checks the proposed hashed closed-process file and
  out-root volume capacity before creating telemetry/collectors or making any
  request. Refusals use existing code2 and a single clear line. The process check
  is once per invocation. Dry runs skip OS checks; unit tests inject providers.
  Existing output-directory creation can leave an empty directory on refusal;
  no measurement/journal/session artifact has started. This is not a retry slot.
- Existing `/api/version` reachability check retained, with fake refusal/pass
  tests. No duplicate probe. No protocol ordering, threshold, registered pin or
  registered decision changes.
- The new JSON is the only added hashed file: **20 ->21**. Changed modules were
  already hashed. All existing manifests must be rebuilt after owner review.

### Focused checks and failure diagnosis

First focused five-file run: **122 passed, 1 failed, 1 warning in19.30 s**.
Failure `test_deny_file_cannot_include_ollama_or_tray[OLLAMA APP.EXE]` at
`tests/test_perf_gate4c.py:205`: expected explicit Ollama protection, got generic
`closed_processes_unreadable`. The `.exe` syntax validation was case-sensitive,
although matching was case-insensitive. Reported before changing it; corrected
validation to IGNORECASE without weakening the assertion/refusal.

New tests after correction: **41 passed, 1 warning in4.69 s**. Strengthened the
activity-invariance case to exercise a valid PASS, valid regression and unbound
error with identical evidence; latest focused result: **43 passed, 1 warning
in10.71 s**. Fakes exercise field nulls, wrap traces plus source-pinned unsigned
arithmetic, phase separation, p95/mean/initial/tail/empty channels, all eight
closed apps, Ollama/tray protection, snapshot/schema/command failures, disk
failure/pass/exact boundary, whole-invocation plans, invocation refusal and pass,
existing reachability paths and new-file hash refusal.

Wrap tests pin the actual C# arithmetic expression and feed fake wrapped values
through the real parser/summary. They do **not** execute native P/Invoke or
compile the C# in CI. Source controls/JSON fakes cannot prove native API behavior.
No test was weakened. Ruff check/format passed on all seven touched Python
files; git diff --check was clean before the final suite.

Final full non-slow suite: **1346 passed, 7 deselected, 1 warning in700.67 s**.
Exactly1303 baseline +43 new tests. No previously passing test failed. All perf
tests are included in this full invocation; the new43 also passed separately.
Both full runs used `.venv\Scripts\python.exe -u -m pytest -m "not slow" -q
--tb=short`, with the existing local test Postgres DSN configured. The single
warning is the existing Starlette TestClient/httpx deprecation. No hardware,
real Ollama or inference was used by the tests.

Final Ruff check and format check: all seven touched Python files pass; git
diff --check is clean. All ten changed/added text files are UTF-8 readable,
LF only, with no trailing whitespace. PowerShell sources remain ASCII.

### Disk arithmetic and limits

Per-run preparation budget at defaults:
15 startup +600 cooling +30 unload settlement +6*3 metadata +120 unload request
+10 idle +120 cold +min(30*120,300+120) warm-up =1333 s.
Full decode budget adds3*12*120 +60 idle +3*120 diagnostics =6073 s.
Prefill adds(10+5)*120 to preparation =3133 s. Calibration uses one12-request
attempt plus unchanged diagnostics =3193 s. These upper-budget inputs are
conservative capacity planning, not expected wall times or a measured guarantee.
The request wall deadline and registered maximums already govern execution.

For total budget T and n telemetry runs: H=ceil(T/1)+n;
G=ceil(T/0.25)+n; estimate=H*63488+(G+n)*512 bytes. The extra n counts initial
samples and GPU headers. Refuse free bytes <2*estimate; equality passes.

| Invocation at default pins | T (s) | H | G | Estimate bytes | Required bytes |
|---|---:|---:|---:|---:|---:|
| L8: two decode +prefill | 15279 | 15282 | 61119 | 1001518080 | 2003036160 |
| L10: four full runs | 24292 | 24296 | 97172 | 1592258560 | 3184517120 |
| L9 calibration: two single attempts | 6386 | 6388 | 25546 | 418641920 | 837283840 |
| L9 detection: two controls +three doses | 30365 | 30370 | 121465 | 1990323200 | 3980646400 |

Volumes are resolved from out-root (nearest existing ancestor), not current
working directory. No disk or process lookup is needed during measured phases.
Raw NDJSON/residency overhead and future engine-count growth are not hard
bounded by these per-record estimates; the2x reserve is headroom, not a quota.

### Owner-provided hardware context (FAKE-labelled smoke / exploratory only)

Nothing in this table is L8/L9/L10 evidence or was run by this agent.

| Owner host smoke, 2026-10-19 | Load | Samples/60s | First sample (s) | Max gap (s) | Mean loop (s) |
|---|---|---:|---:|---:|---:|
| T144642 | idle | 47 | 5.887 | 1.227 | 1.17 |
| T145314 | idle | 45 | 5.884 | 1.462 | ~1.2 |
| T145650 | Ollama decode loop | 40 | 6.089 | 1.608 | 1.38 |
| T150437 | Ollama decode loop, hands-off | 33 | not read | 1.696 | ~1.6 |

Registered max host gap remains3 s; startup15 s is unregistered. Exploratory
hands-off ABA: sampler off/on/off decode63.12 ->62.35 ->62.95 tok/s, suggesting
roughly1.0-1.2% collection overhead. Without a sampler, screenshots/Claude use
coincided with63.07 ->59.3-60.3 tok/s (~5% drop); **cause is not proven**.
Journal size ~62KB per host sample/544 engine instances is owner-supplied.
Closing GPU apps also stopped `ollama app.exe`/the server once. This history
motivates preflights/diagnostics, not a new validity exclusion or threshold.
No real run has yet verified the complete measurement path.

### UNVERIFIED and judgement calls for the owner

1. Add-Type compilation estimate0.2-2s is an engineering guess, **UNVERIFIED**;
   owner must measure the new startup/steady cadence and extra sampler overhead.
   The previous ~5.9-6.1s offsets cannot validate this changed sampler.
2. Native API ABI/runtime, foreground PID races, session/remote-input coverage,
   and accurate attribution of activity are **UNVERIFIED**. Microsoft references:
   [GetLastInputInfo](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getlastinputinfo),
   [Environment.TickCount](https://learn.microsoft.com/en-us/dotnet/api/system.environment.tickcount),
   [GetForegroundWindow](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getforegroundwindow),
   [GetWindowThreadProcessId](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getwindowthreadprocessid).
   References are supplied, not claimed fetched/desk-verified in this no-network
   work. Input ticks can be nonmonotonic; modular32-bit time cannot span multiple
   wraps. Receipt lag can flag input just before a phase. This heuristic is only
   a disclosure signal; null observations never establish hands-off operation.
3. All eight basenames were read in the local owner journal, not guessed, but
   future versions/relaunches are **UNVERIFIED**. Owner must finalise the PROPOSED
   hashed list. No helper/control services are denied; any Ollama-prefixed name
   is rejected in the list itself. Matching is case-insensitive basename equality.
   PROPOSED and OWNER_REVIEWED are accepted build-file statuses; the code does
   not assert owner approval from either string.
4. Closed-app and capacity checks run once per session invocation, before the
   checklist and telemetry. Later app starts and disk consumption are not
   continuously prevented. Original registered guards remain unchanged.
5. 62KiB/512-byte estimates,2x reserve, six metadata-deadline budget, initial
   sample/header padding and the conservative whole-session time budget are
   **unregistered** judgements. Their capacity adequacy under real load is
   **UNVERIFIED**. They may refuse a run that would have fit; they cannot
   selectively invalidate any collected score.
6. The3s process snapshot timeout and real Windows ProcessName/PowerShell UTF-8
   output/disk-volume behavior are **UNVERIFIED** here. Snapshot failures refuse
   safely. The activity sampler now explicitly writes Console output as UTF-8
   to match the existing Python pipe reader.
7. Liveness uses the entire telemetry lifetime and linear p95; it is not new
   decision logic or a scored-phase-only performance statistic. Stop-time is
   frozen before teardown. Old optional-field-free rows remain readable.
8. Real watchdog, simultaneous samplers/collector/inference, real Ollama
   transport/cache semantics, complete foreign CUDA detection, power/CPU coupling,
   warm-up convergence, candidate interval sensitivity, and cross-session trust
   remain **UNVERIFIED**. Existing caveats in earlier reports still apply.
9. Prompts B and C were received during A. B explicitly requires an owner Prompt A
   commit; HEAD remains2d0942f, so rehearsal implementation is **not started**.
   C requests independent Claude Code verification after Codex finishes. No
   independent reviewer or extra full-suite run is claimed here.

Protected-path verification: `git diff --exit-code --` explicitly compared
`perf_gate.py`, `perf_contract.py`, the pre-registration and ADR-022 line by
line and returned0/no diff. The same check covered all named owner modules,
probe/ and the owner fixture directory. No frozen/review test is changed.
All touched Python/JSON/report files were scanned: zero CR bytes. New test/report
writes explicitly use encoding="utf-8", newline="\n"; PowerShell source is ASCII.

### Files

Changed: `src/ledger/perf_loop.py`, `perf_protocol.py`, `perf_preflight.py`,
`perf_runners.py`, `perf_manifest.py`; `tests/test_perf_owner_setup.py`;
`docs/runbooks/run8c-owner.md`.
Added: `src/ledger/perf_closed_processes.json`, `tests/test_perf_gate4c.py`,
this report. No owner/probe/frozen/review/-text fixture changes.

Final `git status --short` (no staging/commit performed):

```text
 M docs/runbooks/run8c-owner.md
 M src/ledger/perf_loop.py
 M src/ledger/perf_manifest.py
 M src/ledger/perf_preflight.py
 M src/ledger/perf_protocol.py
 M src/ledger/perf_runners.py
 M tests/test_perf_owner_setup.py
?? "Claude outputs/"
?? docs/results/run8c-gate4c.md
?? src/ledger/perf_closed_processes.json
?? tests/test_perf_gate4c.py
```

## Prompt B implementation and verification (2026-10-19)

Starting HEAD is **02757b3** on `perf-gate-build`: Prompt A is bbc7541,
followed by owner deny-list commits 6c8c2cd and 02757b3. The latter removes
AMDRSServ.exe because it is a required service. The actual file contains
**14 entries, PROPOSED**. It was not changed by Prompt B. The historical
Prompt A descriptions of eight entries and uncommitted work above are kept
as records of that earlier state.

The full suite at 02757b3 was confirmed before Prompt B: **1346 passed,
7 deselected, 1 warning in 730.12 s**, exit 0. It was not rerun before
implementation. No commit, staging, hardware sampler, real inference,
manifest binding, pin capture or performance evidence collection was performed
by this agent. L8/L9/L10 remain **NOT MEASURED**.

### Rehearsal command and the exact protocol seam

`python scripts/perf/setup.py rehearse --out-root scratchpad/rehearsals`
uses `PerfContract()` defaults without a contract/pins/manifest input. The
only workload identity change is `perf-decode-rehearsal-v1`, an explicit
non-evidence marker, plus computation of the effective client-configuration
hash. Model/version, request options, guards, warm-up, timeouts and telemetry
cadence retain their defaults. No baseline, expected residency, memory
interval, allowlist, power pin or CUDA qualification is invented.

The real telemetry/collector construction formerly inside
`Session.environment` was moved verbatim into `production_environment`.
Both gate sessions and rehearsals call that factory, followed by the same
`perf_protocol.run_once`. It starts the GPU/host loop processes and the
residency sampler/collector together, then follows the same preflight,
unload, cold load, stability warm-up, scored work, idle and diagnostic path.

The protocol seam is `RunEnvironment.rehearsal=False` by default. Only an
explicit rehearsal environment with the rehearsal workload identity may
accept an **absent** model-export pin; the already-required `/api/show`
metadata call still runs and its observed hash is recorded. An explicitly
supplied mismatching pin is still refused. Normal runs retain their existing
strict comparison. The other seam is `scored_requests_per_attempt`, default
12; a nondefault value is refused unless the environment is a labelled
rehearsal. The optional `--short` uses four requests from each of the three
existing attempt prompt blocks. It does not change warm-up or telemetry.

Outputs are restricted through the existing real-run out-root guard,
including virtual rehearsals. A report, observational manifest and every
JSONL row carry **FAKE-LABELLED REHEARSAL - NOT EVIDENCE**, `fake=true` and
`rehearsal=true`. The manifest records all **23** runner-file hashes, script
hash, contract snapshot and mode/counts; its on-disk SHA-256 is retained in
the report and journal. The code hashes are checked again after collection;
a change prevents a completion verdict. The journal's hash and actual byte
size are recorded after its final row.

The report and console include completion verdict, core reasons, GPU/host/
residency liveness (count, first offset, maximum receipt gap, mean and p95
period, tail gap, failure), warm-up/scored owner activity, total wall time and
journal sizes. `COMPLETED_NOT_EVIDENCE`/exit 0 means only that stable warm-up,
all selected scored requests and three diagnostic requests completed without
latched infrastructure failure or a code change. It does **not** certify
condition validity. The unchanged core result/guard report is retained;
unbound and absent-pin reasons remain visible. Short mode also fails the
unchanged core's twelve-request shape check. Incomplete collection returns 2.

### Import separation

The thin CLI refuses markers before either `perf record` submits or
`perf run --evidence` creates a frozen run. `/v1/perf/records` rejects retained
markers in envelopes, evidence, snapshots and artifact references before
storage, including with ordinary model pins and `source=owner`. The shared
runner input loader also refuses rehearsal documents. The distinct workload
identity in the snapshot and labelled evidence protect extracted payloads
when an outer label is omitted. No import-ready `record` or proposal is
emitted. These are accidental-import barriers, not authentication against a
person deliberately rewriting every provenance marker and hash.

### Timing arithmetic (illustrative and conservative, not measurements)

One full rehearsal has one cold request, stability warm-up, **3 x 12 = 36**
scored requests, a 60 s idle interval and three diagnostic requests. Each
request retains the 120 s deadline and 400-token cap. Warm-up is at least
90 s/six requests and at most 30 requests/300 s, assessed after each request.

Using only the owner's exploratory approximately 63 tok/s decode observation
as an illustration: 400 / 63 = 6.35 s/request. Reaching 90 s at that duration
would take ceil(90 / 6.35) = 15 warm-up requests, about 95.24 s. The decode-only
sum is (1 + 15 + 36 + 3) x 400 / 63 + 10 pre-load idle + 60 post-score idle
= **419.21 s**, about seven minutes, plus sampler startup, metadata, cooling,
unload and cold/prompt-evaluation costs. This is a planning illustration,
not a wall-time prediction or a promise that warm-up will converge. Responses
can end before 400 tokens; load/prefill and host scheduling are not decode.

The conservative disk-planning budget is much longer than 25 minutes:

- Preparation = 15 startup + 600 cooling + 30 unload/settle + 6 x 3 metadata
  + 120 unload POST + 10 idle + 120 cold + min(30 x 120, 300 + 120) warm-up
  = **1333 s**.
- Full = 1333 + 3 x 12 x 120 scored + 60 idle + 3 x 120 diagnostics
  = **6073 s**, 101 min 13 s.
- Optional SHORT = 1333 + 3 x 4 x 120 scored + 60 idle + 3 x 120 diagnostics
  = **3193 s**, 53 min 13 s. The illustrative decode sum becomes
  (1 + 15 + 12 + 3) x 400 / 63 + 10 + 60 = **266.83 s**, before other costs.

Short mode cuts only scored counts and offers no 25-minute upper guarantee.
These are conservative capacity estimates, not new execution deadlines.
Full rehearsal is the owner-run default before L8; short mode explicitly
has less workload coverage. No runtime was observed on hardware here.

### Observations retained and documentation updates

The [owner hardware table above](#owner-provided-hardware-context-fake-labelled-smoke--exploratory-only)
remains **FAKE-labelled smoke/exploratory context only**. Its loaded hands-off
row has 33 samples in 60 s and max gap 1.696 s (about 1.70 s), against the
unchanged 3.0 s host bound. The owner-provided ABA off/on/off speeds are
63.12 -> 62.35 -> 62.95 tok/s. Screenshots/Claude interaction coincided with
63.07 -> 59.3-60.3 tok/s in a separate sampler-free observation. **The cause
of that desktop-interaction effect is not proven.** No derived overhead or
causal finding is needed for rehearsal. Those observations precede the
activity-enabled sampler and cannot verify its added startup/runtime cost.
No historical row was relabelled as a complete production-path run.

The Gate 4/Gate 4b reports gain append-only pointers to this owner-observed
hardware context; their earlier not-run/unverified statements remain history.
The runbook now uses an explicit absolute scratchpad path, closes every
deny-list app including Claude, starts `ollama app.exe` and checks
`/api/version`, runs host smoke first after a reboot before other setup,
requires hands-off collection and pasting only after completion, then gives
the rehearsal command/report checklist. Pin capture and manifest rebuilding
follow final deny-list review. No required control service is denied/stopped.

### Validation, outstanding addendum, files and limits

Focused fake-only rehearsal/Prompt A/owner-setup validation: **103 passed,
1 warning in 19.34 s**, including 20 new rehearsal tests. After the final
small label-exception/timing changes, all 20 rehearsal tests passed again
(the combined command reached 21 passes, then exited because the CLI database
fixture needed LEDGER_TEST_DATABASE_URL). Re-running the CLI/fixed-fake-pin
files with the existing native test Postgres DSN gave **10 passed, 1 warning
in 8.30 s**, exit 0. This was a focused database-backed correctness test,
not hardware inference. Ruff check and format pass (158 files); diff checks
pass and all 15 touched/added files contain zero CR bytes.
No hardware command was run. At that handoff, the single final full non-slow suite was held for the
then-missing B5-B9 addendum. That addendum has now been provided; its
implementation and final validation are recorded below. The confirmed 02757b3
baseline above is not presented as a test of these edits.

Changed files: `scripts/perf/setup.py`, `src/ledger/api/performance.py`,
`src/ledger/perf_cli.py`, `perf_manifest.py`, `perf_preflight.py`,
`perf_protocol.py`, `perf_runners.py`, `tests/test_perf_owner_setup.py`,
this report, `docs/results/run8b-gate4.md`, `run8b-gate4b.md`, and
`docs/runbooks/run8c-owner.md`. Added: `src/ledger/perf_labels.py`,
`src/ledger/perf_rehearsal.py`, `tests/test_perf_rehearsal.py`.

Judgement calls: use completion-only terminology without reinterpreting any
core guard; retain the unbound snapshot rather than inventing missing pins;
use four scored requests per attempt for optional short mode; reject retained
rehearsal markers on all input boundaries; use one labelled journal for all
channels so the size report is an actual single-file size. No registered
numeric value or decision logic was changed.

**UNVERIFIED:** simultaneous real samplers/collector/inference cadence and
watchdog behavior, activity APIs/startup, real warm-up convergence, actual
wall time/journal growth, owner shell/runbook execution and physical provenance.
An idle smoke or synthetic completion cannot verify any of those. The
pre-existing CUDA-detection, power/CPU coupling, caching and cross-session
limitations above remain.

Final worktree status for Prompt B (no staging or commit):

```text
 M docs/results/run8b-gate4.md
 M docs/results/run8b-gate4b.md
 M docs/results/run8c-gate4c.md
 M docs/runbooks/run8c-owner.md
 M scripts/perf/setup.py
 M src/ledger/api/performance.py
 M src/ledger/perf_cli.py
 M src/ledger/perf_manifest.py
 M src/ledger/perf_preflight.py
 M src/ledger/perf_protocol.py
 M src/ledger/perf_runners.py
 M tests/test_perf_owner_setup.py
?? "Claude outputs/"
?? src/ledger/perf_labels.py
?? src/ledger/perf_rehearsal.py
?? tests/test_perf_rehearsal.py
```

Read-only protected-path comparison against 02757b3 returned no differences
for `perf_gate.py`, `perf_contract.py`, the pre-registration, ADR-022, probe/
and the fixture directory. Hashing all 23 manifest entries succeeded. The
status snapshot above records the Prompt B handoff before the addendum; the
final status and full-suite result below supersede that pending state.

## B5-B9 addendum: final implementation and validation

B5: `session_ollama_check` uses the existing collector's metadata transport
and existing 3 s contract metadata deadline to GET `/api/version`, with no
journal or generation request. Unreachable, malformed, missing or mismatching
versions produce one `REFUSED (exit 2): ollama_session_unavailable: ...` line.
Every real L8, L10, L9 calibration and L9 detection session performs this check
before the checklist or output creation. Dry sessions use a MockTransport to
the existing virtual server. The existing per-run `capture_identity()` check
is unchanged by the addendum.

B6: real sessions explicitly require `OWNER_REVIEWED` in the actual deny-list
file. A PROPOSED list refuses with owner review/rebuild instructions. Dry
sessions and both real/virtual rehearsals can use PROPOSED, print a warning
and record its actual status. Session/run documents retain it in
`build_preflight.closed_file_status`; L8 prefill and L9 pair/round summaries
also retain build-preflight data. Rehearsal prints the status and records it
in its report, manifest and every journal row. The repository deny file was
**not edited**: **14 entries, PROPOSED**. No approval is inferred from a test
fixture that locally supplies OWNER_REVIEWED.

B7: console UTF-8 initialization is wrapped in try/catch so this optional
setup cannot kill sampler startup. PowerShell emits a foreground name only
for printable ASCII (U+0020 through U+007E). A non-ASCII/non-printable name
becomes null and sets `foreground_non_ascii=true`. The Python parser applies
the same report-only normalization and accepts retained journals without the
optional flag. Guard fields, HostSample and core decisions are unchanged.
No real PowerShell sampler was launched to validate runtime behavior.

B8 was small/local and is implemented. `_out_dir(create=False)` validates and
chooses the output path without writing it. Each session completes app,
review-status, capacity and Ollama checks plus the owner checklist before
`mkdir`. Failed setup creates no session folder or session/run/slot/pair/
round document. Rehearsal uses the same ordering before its manifest/journal.
Once protocol execution begins, invalid/partial captures remain preserved;
this does not erase a run that actually started.

B9: rehearsal permits PROPOSED only with a warning, prints the status,
performs its Ollama session check, keeps ASCII-safe diagnostics, and creates
no folder on setup refusal. Its existing strict output-root guard applies
before any provider is invoked. Tests replace HTTP, process, disk and
hardware/environment providers; none launches real hardware or inference.

Focused addendum/rehearsal/Prompt A checks: **91 passed, 1 warning in 18.70 s**.
This includes **28 new addendum tests** and the 20 Prompt B rehearsal tests.
Final full non-slow suite, run **once after all Prompt B and B5-B9 edits**:
**1394 passed, 7 deselected, 1 warning in 743.17 s**, exit 0. No failures,
errors or skipped tests. The warning is the existing Starlette/httpx TestClient
deprecation. Console log: `scratchpad/non-slow-prompt-b-final-20261019-224737.log`;
JUnit: `scratchpad/non-slow-prompt-b-final-20261019-224737.xml`.
No earlier full-suite run was performed during this implementation.

Final source check: Ruff lint passes; Ruff format check passes (171 files);
diff whitespace checks pass. All 18 changed/added files use LF with zero CR bytes. Manifest hashed-file count remains **23**: the addendum
adds tests and uses already-hashed runtime modules, with no new runner module.
The diff for `perf_gate.py`, `perf_contract.py` and the pre-registration is
**zero lines**. ADR-022, probe/ and retained fixtures are also unchanged.

Additional judgement calls: require version equality as well as reachability
at session setup, using the same pinned version/deadline as per-run metadata;
treat an unconfirmed checklist as a setup refusal before output creation;
apply the printable-ASCII policy to control characters too, under the same
`foreground_non_ascii` diagnostic flag. These are preflight/report choices,
not registered measurement changes. A successful session check cannot keep
Ollama alive afterwards; the unchanged per-run check remains necessary.

UNVERIFIED: real Windows console/encoding failure behavior, optional activity
API behavior and startup/cadence after the ASCII change; simultaneous real
samplers/collector/inference and watchdog behavior; actual hardware rehearsal
wall time and journal growth. Session metadata reachability/version is not
inference health, physical provenance or continuous process exclusion.
The earlier CUDA, power/caching and cross-session limitations remain.

Final changed/added files (18 total): `scripts/perf/setup.py`;
`src/ledger/api/performance.py`; `src/ledger/perf_cli.py`, `perf_labels.py`,
`perf_loop.py`, `perf_manifest.py`, `perf_preflight.py`, `perf_protocol.py`,
`perf_rehearsal.py`, `perf_runners.py`; `tests/test_perf_gate4c.py`,
`test_perf_owner_setup.py`, `test_perf_rehearsal.py`, `test_perf_session_setup.py`;
`docs/results/run8b-gate4.md`, `run8b-gate4b.md`, this report and
`docs/runbooks/run8c-owner.md`. No staging or commit. The final worktree status is recorded below.

Final `git status --short` after the single final suite:

```text
 M docs/results/run8b-gate4.md
 M docs/results/run8b-gate4b.md
 M docs/results/run8c-gate4c.md
 M docs/runbooks/run8c-owner.md
 M scripts/perf/setup.py
 M src/ledger/api/performance.py
 M src/ledger/perf_cli.py
 M src/ledger/perf_loop.py
 M src/ledger/perf_manifest.py
 M src/ledger/perf_preflight.py
 M src/ledger/perf_protocol.py
 M src/ledger/perf_runners.py
 M tests/test_perf_gate4c.py
 M tests/test_perf_owner_setup.py
?? "Claude outputs/"
?? src/ledger/perf_labels.py
?? src/ledger/perf_rehearsal.py
?? tests/test_perf_rehearsal.py
?? tests/test_perf_session_setup.py
```

## New unregistered build/report parameters

| Parameter or implementation choice | Value | Source |
|---|---|---|
| Closed-process configuration | PROPOSED 14 executable basenames at 02757b3 (Prompt A initially eight); once per invocation | `perf_closed_processes.json`; `perf_runners.Session.__init__` |
| Process snapshot timeout | 3s | `perf_preflight.py:48` (PROCESS_SNAPSHOT_TIMEOUT_S) |
| Host journal estimate | 62*1024 =63488 bytes/sample | `perf_preflight.py:45` (HOST_JOURNAL_BYTES) |
| GPU journal estimate | 512 bytes/sample or header | `perf_preflight.py:46` (GPU_JOURNAL_BYTES) |
| Required free-space multiplier | 2x; equality passes | `perf_preflight.py:47` (DISK_RESERVE_FACTOR) |
| Metadata planning allowance | Six max_host_gap_s deadlines per run | `perf_preflight.py:57` (journal_estimate) |
| Startup/cooling/unload planning inputs | Existing unregistered15/600/30s, unchanged | `perf_protocol.STARTUP_S/COOL_WAIT_S/UNLOAD_WAIT_S` |
| Warm-up planning overrun allowance | One existing120s request deadline after300s, bounded by30 requests | `perf_preflight.py:57` (journal_estimate); does not change execution |
| Initial sample and header padding | One initial sample/channel/run and one GPU header/run | `perf_preflight.py:57` (journal_estimate) |
| Liveness percentile | p95 inclusive linear interpolation, null without a period | `perf_loop.py:822` (record) |
| Activity phase alignment | First request start through last request end, receipt timestamps; strict idle<elapsed | `perf_protocol.py:285` (run_once); `perf_loop.py:380` (activity_summary) |
| Activity compilation budget estimate | Extra0.2-2s, UNVERIFIED; no new timeout/guard | `perf_loop` docstring/script |
| Rehearsal mode | `RunEnvironment.rehearsal=False` normally; explicit rehearsal accepts only an absent export pin and records the observed hash | `perf_protocol.run_once`; no real-run bypass |
| Rehearsal identity/labels | `perf-decode-rehearsal-v1`, FAKE-LABELLED REHEARSAL - NOT EVIDENCE, `fake=true`, `rehearsal=true` | `perf_labels.py`; non-evidence build identity |
| Short scored count | 4 requests per existing attempt; 3 attempts retained; full default 12 | `perf_rehearsal.SHORT_REQUESTS_PER_ATTEMPT`; unregistered rehearsal-only count |
| Rehearsal completion | Stable warm-up, selected scored requests and 3 diagnostic requests completed; no infra failure or code-hash change | `perf_rehearsal.rehearse`; lifecycle verdict, not gate validity |
| Rehearsal output | `scratchpad/rehearsals` default; resolved out-root guard even with virtual transport; creation only after setup passes | `setup.py rehearse` / `_out_dir` |
| Rehearsal capacity plan | Existing journal estimate uses selected scored count; unchanged reserve and other budgets | `perf_preflight.journal_estimate`; full 6073 s / short 3193 s planning estimates |
| Owner shell version-check timeout | 3 s, matching the existing metadata deadline; manual wait for app startup | Runbook only; no new sampler timeout |
| Session version preflight | `/api/version` with the existing max_host_gap_s (3 s) metadata deadline and pinned version equality; no retries/journal | `perf_preflight.session_ollama_check`; runs before checklist/output |
| Deny-list review status | OWNER_REVIEWED required for real sessions; PROPOSED allowed with warning/status record for dry sessions/rehearsals | `closed_process_config`, Session, rehearse; repository status unchanged |
| Setup output ordering | Choose/validate path first; mkdir only after session checks and confirmed checklist | `_out_dir(create=False)` and owner entry points; invalid started captures still retained |
| Foreground name display | Only printable ASCII U+0020 through U+007E; otherwise null + foreground_non_ascii=true; best-effort console UTF-8 initialization | `perf_loop` script/parser; diagnostics only |

All registered values and decisions remain frozen. Existing unregistered
parameters are listed in Task0's audit table; none is silently reclassified as
registered. Numeric format/version identifiers,
hash lengths and units are representation mechanics, not new guard thresholds.
