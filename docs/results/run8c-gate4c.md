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

## New unregistered build/report parameters

| Parameter or implementation choice | Value | Source |
|---|---|---|
| Closed-process configuration | PROPOSED eight observed executable basenames; once per invocation | `perf_closed_processes.json`; `perf_runners.Session.__init__` |
| Process snapshot timeout | 3s | `perf_preflight.py:48` (PROCESS_SNAPSHOT_TIMEOUT_S) |
| Host journal estimate | 62*1024 =63488 bytes/sample | `perf_preflight.py:45` (HOST_JOURNAL_BYTES) |
| GPU journal estimate | 512 bytes/sample or header | `perf_preflight.py:46` (GPU_JOURNAL_BYTES) |
| Required free-space multiplier | 2x; equality passes | `perf_preflight.py:47` (DISK_RESERVE_FACTOR) |
| Metadata planning allowance | Six max_host_gap_s deadlines per run | `perf_preflight.py:57` (journal_estimate) |
| Startup/cooling/unload planning inputs | Existing unregistered15/600/30s, unchanged | `perf_protocol.STARTUP_S/COOL_WAIT_S/UNLOAD_WAIT_S` |
| Warm-up planning overrun allowance | One existing120s request deadline after300s, bounded by30 requests | `perf_preflight.py:57` (journal_estimate); does not change execution |
| Initial sample and header padding | One initial sample/channel/run and one GPU header/run | `perf_preflight.py:57` (journal_estimate) |
| Liveness percentile | p95 inclusive linear interpolation, null without a period | `perf_loop.py:822` (record) |
| Activity phase alignment | First request start through last request end, receipt timestamps; strict idle<elapsed | `perf_protocol.py:283` (run_once); `perf_loop.py:380` (activity_summary) |
| Activity compilation budget estimate | Extra0.2-2s, UNVERIFIED; no new timeout/guard | `perf_loop` docstring/script |

All registered values and decisions remain frozen. Existing unregistered
parameters are listed in Task0's audit table; none is silently reclassified as
registered. Tick widths/unit conversions/UTF-8 and null representation are API
or serialization mechanics, not new decision parameters.

