# Run 8C owner procedure

**Procedure only. L8, L9 and L10 are NOT MEASURED.** All commands below are
owner-run. Rehearsal outputs are never evidence. Finish review and the one
final full non-slow suite before creating manifests. A later runner/library
or deny-list edit invalidates existing manifests; preserve them and do not
rehash midway through an experiment.

## 1. Close apps, start Ollama, then startup host smoke

For a post-reboot L8 session, perform this startup host smoke first after
closing startup apps and starting Ollama, before other setup, service checks,
exports, pin capture or inference. It checks the current sampler startup
against the existing **15 s** silence allowance. Do this after every reboot
before its L8 session; an earlier smoke from another boot cannot establish
startup behavior on this boot.

The **Claude desktop app and every executable in the deny list must be closed**.
Review the actual file, including the Codex daemon and browsers, and retain
required driver/control services and Ollama's tray/server. Record fan mode
before closing optional control UIs. Once a smoke, rehearsal or measurement
starts, leave the machine hands-off: no screenshots, keyboard/mouse input,
Claude interaction or other desktop use. Answer checklists before collection
starts; paste results only after the command ends. No tests, builds, competing
inference or background judge work may overlap these commands.

Use this explicit directory in every owner shell. If making a new campaign,
choose another concrete directory under the same scratchpad before creating
pins; keep one campaign's paths across sessions. Do not paste an angle-bracket
placeholder literally or overwrite prior campaign inputs.

```powershell
Set-Location D:\PROJECTS\Ledger
$py = (Resolve-Path .venv\Scripts\python.exe).Path
$work = 'D:\PROJECTS\Ledger\scratchpad\run8c'
New-Item -ItemType Directory -Force -Path $work | Out-Null
$ollamaInstall = Join-Path $env:LOCALAPPDATA 'Programs\Ollama'
$ollamaExe = (Resolve-Path (Join-Path $ollamaInstall 'ollama.exe')).Path
$ollamaApp = (Resolve-Path (Join-Path $ollamaInstall 'ollama app.exe')).Path
if (-not (Get-Process -Name 'ollama app' -ErrorAction SilentlyContinue)) {
    Start-Process -FilePath $ollamaApp -WindowStyle Hidden
}
Read-Host 'Wait for Ollama startup, then press Enter to check /api/version'
$version = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 3 -ErrorAction Stop
$version
if ($version.version -ne '0.35.1') { throw 'Ollama version differs from the registered version' }
& $py scripts\perf\setup.py host-smoke --seconds 60 --ollama-exe $ollamaExe --out-root "$work\smoke"
$hostSmokeExit = $LASTEXITCODE
if ($hostSmokeExit -ne 0) { throw "Host smoke failed: $hostSmokeExit" }
```

Starting `ollama app.exe` is intentional: an earlier app-closing pass stopped
the server. Check `/api/version` after closing apps and before any smoke,
rehearsal or measurement command; repeat the check if anything was closed or
restarted since it succeeded. The metadata check launches no inference.
Report startup offset, count, gaps and smoke exit/verdict only after it ends.

## 2. Services and owner preflight

After the startup smoke, keep Ledger and Postgres running throughout
L8/L9/L10. Use the deployment already chosen by the owner. For the repository's Compose deployment, these are the exact
bootstrap commands (omit bootstrap if already running):

```powershell
Set-Location D:\PROJECTS\Ledger
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://127.0.0.1:8080/healthz
docker compose run --rm api admin create-project run8c-perf --store-content
docker compose run --rm api admin issue-key run8c-perf run8c-owner --reason 'Run 8C performance review'
```

Keep the issued key private. Do not paste it into the reviewer transcript.
An existing project needs only its existing key; do not recreate it. Compose
uses `ledger` on port 5433 by default, whereas the test DSN below is a separate
owner-managed Postgres instance. Do not silently substitute one for the other.

```powershell
$py = (Resolve-Path .venv\Scripts\python.exe).Path
$env:LEDGER_TEST_DATABASE_URL = 'postgresql://ledger@127.0.0.1:55433/ledger_test'
& $py -c "import os, psycopg; c=psycopg.connect(os.environ['LEDGER_TEST_DATABASE_URL'], connect_timeout=5); print(c.execute('select current_database(), inet_server_port()').fetchone()); c.close()"
if ($LASTEXITCODE -ne 0) { throw 'Start the owner-managed test Postgres before continuing' }
$env:LEDGER_URL = 'http://127.0.0.1:8080'
$privateKey = Read-Host 'Ledger API key' -AsSecureString
$env:LEDGER_API_KEY = [System.Net.NetworkCredential]::new('', $privateKey).Password
& $py -m ledger.cli perf pending --json
if ($LASTEXITCODE -ne 0) { throw 'Ledger/key check failed' }
```

Paste back: checkout branch/HEAD, `docker compose ps` if used, health response,
database/port connection result, and pending command exit code. Stop if services
or authentication fail. No test suite or worker/judge activity may overlap a
measurement. The performance import API does not require a judge.

Before freezing pins/manifests, review `src/ledger/perf_closed_processes.json`.
It is seeded **PROPOSED**, using executable basenames observed in the owner's
host journals and subsequent Get-Process observations. At 02757b3 it has
14 entries, including Radeon UI helpers, NVIDIA Web Helper, Codex, Chrome
and Edge; it remains PROPOSED. AMDRSServ.exe is excluded as a required service.
Correct any changed executable names, then mark the file
`OWNER_REVIEWED` when satisfied. Do not include Ollama, `ollama app.exe`, AMD
services, or generic WebView/CefSharp helpers. The file is hashed into every
runner manifest; finalise it before rebuilding manifests. A later edit makes
an existing manifest fail its hash check. No app is closed automatically.

Before the checklist or output creation, every real L8/L9/L10 invocation
requires `OWNER_REVIEWED`; `PROPOSED` refuses with an instruction to review
the deny list and rebuild manifests. Dry sessions and rehearsals may use
`PROPOSED`, but print a warning and retain `closed_file_status` in their
artifacts. The repository list is still PROPOSED; this implementation does
not approve it. Each real session invocation checks the closed-app names
once and checks free space on the resolved output volume. Either refusal is
`REFUSED (exit 2): ...`, naming running apps or the required/free bytes.
The disk estimate uses 62 KiB per planned host sample plus 512 bytes per GPU
sample/header, and requires twice that estimate. It budgets all runs in the
invocation, including L8 prefill, cooldown, warm-up and diagnostic time.
These are **unregistered build parameters**, not new validity thresholds.
Recheck conditions if apps reopen: this preflight is not continuous process
exclusion. A session-level `/api/version` metadata check then verifies reachability
and the expected version before the checklist and before creating a session
folder, journal or run/slot document. A failure prints one
`REFUSED (exit 2): ollama_session_unavailable: ...` line and leaves no new
output folder, so a preflight refusal does not consume the session number.
The per-run identity check remains in place: a server failure after session
preflight still invalidates that run and must be reported.

Before each smoke check and each measurement session:

- Save work; close optional ChatGPT/Claude/Codex, WhatsApp, browsers, Edge
  WebView hosts, Rainmeter and other GPU-using desktop apps.
- Record the exact fan/performance mode before closing optional Acer UI apps;
  retain required control services.
- Stop competing compute, video/3D work, tests, builds and judge runs. Keep
  only the required service processes and owner shell. Confirm foreign CUDA
  detection coverage or the explicitly approved qualification.
- Use AC power and the registered power scheme. Cool the GPU to at most
  40 C before starting a measurement. Answer the runner's four checklist
  questions with literal `yes`, then give the recorded performance mode and
  the truthful reboot answer.

```powershell
$freeGiB = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
'Free RAM: {0:F3} GiB' -f $freeGiB
if ($freeGiB -lt 3) { throw 'Free RAM must be at least 3 GiB' }
powercfg /getactivescheme
$ollamaExe
```

## 3. GPU smoke and one rehearsal before the first L8 session

After the startup host smoke and the service/preflight checks:

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 3 -ErrorAction Stop
& $py scripts\perf\setup.py gpu-smoke --seconds 60 --out-root "$work\smoke"
$gpuSmokeExit = $LASTEXITCODE
if ($gpuSmokeExit -ne 0) { throw "GPU smoke failed: $gpuSmokeExit" }
```

These smoke commands launch sampler processes only. Their FAKE-labelled files
are refused by `/v1/perf/records`. GPU maximum gap is 2 s; host maximum gap is
3 s. Idle smoke does not establish simultaneous sampler/collector/inference
behavior. Run **one full rehearsal before the first L8 session**, before pins
or manifests exist:

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 3 -ErrorAction Stop
& $py scripts\perf\setup.py rehearse --ollama-exe $ollamaExe --out-root "$work\rehearsals"
$rehearsalExit = $LASTEXITCODE
"Rehearsal exit: $rehearsalExit"
if ($rehearsalExit -ne 0) { throw 'Rehearsal incomplete; preserve artifacts and report the failure' }
```

This executes the production `run_once` path with both sampler processes,
residency collector, real Ollama, unchanged warm-up and all three scored
attempts. Every artifact and journal row says
**FAKE-LABELLED REHEARSAL - NOT EVIDENCE**. No frozen contract or owner manifest
is required. Rehearsal prints the deny-list status, applies the same local
app/disk and session Ollama checks, and asks for the checklist before creating
any output folder. PROPOSED is accepted with an explicit warning. Its
manifest, report and journal rows retain `closed_file_status`. The rehearsal
records its own code-hash manifest, default
contract snapshot, observed model-export hash, raw collection and summaries.
It cannot propose, import, bind B, supply an L8 session or enter an aggregate.

`COMPLETED_NOT_EVIDENCE` (exit 0) means collection reached all requested phases.
It is not a condition-validity verdict or gate PASS. Inspect the retained core
exit/reasons, channel failures, guard results and preflight refusals. Missing
pins remain missing: the rehearsal does not silently invent an allowlist,
power pin, expected residency, interval or baseline. An unbound core decision
is expected. `INCOMPLETE_NOT_EVIDENCE` returns 2. Do not automatically retry or
use a later successful rehearsal to conceal earlier failures.

The optional `--short` is a labelled **SHORT** rehearsal with four scored
requests in each of three attempts rather than twelve. Warm-up, cold load,
samplers, request timeouts and the 60 s idle/three diagnostic requests are
unchanged. Its short measurement is invalid under the unchanged core; it
cannot substitute for a full rehearsal's workload coverage. The timing
arithmetic and conservative upper budgets are in the Gate 4c report. No
25-minute completion guarantee is made, including for short mode.

After the command ends, paste: the FULL/SHORT label, output path, exit code,
completion verdict, core reasons, three-channel liveness table (samples,
first offset, max gap, mean/p95 period, tail gap and failure), owner-activity
summary for warm-up/scored phases, total wall time, journal byte sizes and
hash, code/manifest/contract hashes, and all preflight/infra failures. Retain
`rehearsal.json`, `rehearsal-manifest.json` and the entire labelled journal.
Do not run `ledger perf record` or `ledger perf run --evidence` on any of them;
both import commands and the HTTP endpoint refuse rehearsal markers.

### Freeze owner inputs only after review

Finalise the actual deny list first, then complete review/tests. Only then
run `capture-pins`, construct the L8 contract and rebuild the runner manifest.
If later edits change code or the deny list, preserve old outputs, complete
review again and create new manifests before new evidence collection. Never
regenerate a manifest inside an experiment to hide a changed input.

`$ollamaExe` must be the exact **server** executable path. Review it against the
running server; a CLI shim is insufficient. `capture-pins` now computes the
settings hash using the sampler's exact PowerShell/UTF-8/LF canonicalization,
and the canonical hash of a required complete owner-exported `/api/show` JSON
file. The command itself makes no network request and launches no inference.
The three remaining pins are required owner declarations with no defaults:
performance mode, an allowlist JSON array of exact lowercase executable paths,
and the approved CUDA coverage/qualification reference. It prints all five
values for review and refuses to overwrite `pins.json`.

Provide the complete raw export as `$work\model-show.json`, and the reviewed
allowlist as `$work\process-allowlist.json`, before this step. The export is
for `ledger-judge-qwen3-4b-8k`; preserve all fields from `/api/show`, not a
hand-picked subset. Do not replace a missing export with guessed metadata.
Owner export, metadata only (do not run alongside measurements):

```powershell
if (Test-Path "$work\model-show.json") { throw 'Use a fresh export path; preserve the previous export' }
$showResponse = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:11434/api/show' -Method Post -ContentType 'application/json' -Body '{"model":"ledger-judge-qwen3-4b-8k"}'
[System.IO.File]::WriteAllText("$work\model-show.json", $showResponse.Content, [System.Text.UTF8Encoding]::new($false))
```

After reviewing the allowlist file, capture pins and set up the contract:

```powershell
$mode = Read-Host 'Exact reviewed performance mode'
$cudaReference = Read-Host 'Approved CUDA coverage or qualification reference'
& $py scripts\perf\setup.py capture-pins --model-export-json "$work\model-show.json" --performance-mode $mode --process-allowlist "$work\process-allowlist.json" --cuda-guard-reference $cudaReference --out "$work\pins.json"
if ($LASTEXITCODE -ne 0) { throw 'Pin capture failed; review the refusal without replacing old pins' }
& $py scripts\perf\setup.py l8-contract --pins "$work\pins.json" --out "$work\l8-contract.json"
if ($LASTEXITCODE -ne 0) { throw 'Contract setup failed' }
& $py scripts\perf\setup.py manifest --experiment L8 --contract "$work\l8-contract.json" --out "$work\l8-manifest.json"
if ($LASTEXITCODE -ne 0) { throw 'Manifest setup failed' }
```

Registered defaults include model digest, server/client Ollama 0.35.1, driver,
power limits and workload. Setup does not discover or approve replacements;
a mismatch is a refusal. Compare the hash with the subsequent host-smoke rows
and inspect every channel before accepting the pins. Keep the complete pins
and manifests for review.

Paste back: free RAM, scheme, exact executable path, checklist/mode and CUDA
qualification, contract/manifest hashes, setup exit codes. Do not include keys.

### Sampler observability and smoke interpretation

Host counters now use persistent .NET `PerformanceCounter` objects, with
one process snapshot each iteration and instance discovery on a fixed **5 s**
schedule. A newly created CPU/GPU counter's first `NextValue` is a priming
zero and is **excluded**, leaving a blind sampling interval (about one second)
before its second read. CPU priming delays the first emitted host row. A new
GPU engine may also wait up to 5 s plus one iteration's scheduling delay to
be discovered; a short-lived instance may be missed altogether. Vanished
instances are disposed and skipped. These are explicit observability limits,
not proof that foreign CUDA/engine activity is absent.

Host rows also contain report-only `idle_input_s` and `foreground_process`
(process name only; no window title). The input/foreground P/Invoke type is
compiled once per sampler process; estimated additional startup is 0.2-2 s,
**UNVERIFIED**, on top of the observed roughly 5.9-6.1 s first-sample offset.
The 15 s startup-silence allowance is an unregistered build parameter; owner
smoke must verify startup still fits well inside it. A compile/API failure
records null diagnostics and does not make required host counters unreadable.
Console UTF-8 configuration is now best-effort; a failure cannot terminate
the sampler at startup. A foreground name is emitted only if every character
is printable ASCII. Otherwise it is null with `foreground_non_ascii: true`.
This optional flag stays in raw diagnostics and never enters HostSample or
the decision core. This change still needs owner startup smoke verification;
it does not establish that other non-ASCII required host fields are portable.
Unsigned input ticks wrap every roughly 49.7 days; session-specific input,
SendInput/nonmonotonic ticks and receipt delay limit this heuristic. Windows
API behavior and added sampler overhead remain UNVERIFIED on this machine.

Each full run reports `meta.owner_activity` separately for warm-up and scored
requests: detected input, minimum observed idle time, foreground names and
observation counts. Nulls/no observations do not prove inactivity. This report
never changes a decision, exit code or validity; retain and disclose input
events rather than silently replacing a run. `telemetry` records each channel's
count, first-sample offset, maximum receipt gap, mean/p95 period and tail gap.
These describe the entire telemetry lifetime, not just the scored phase.
Paste these summaries after each session alongside the existing run report.

The active scheme GUID is queried every iteration. Settings are exported and
hashed at startup and on GUID change, on iterations separate from counter
enumeration/reads. A refresh failure clears the hash and reports an error;
it cannot reuse the previous scheme's hash. **Settings edits under the same
GUID are not detected.** Freeze power settings for the run and report any
such edit; the cached hash describes the last export, not a fresh per-second
dump. This cadence interpretation follows pre-registration line 316
("GUID alone does not prove identical settings, so export/hash scheme settings
too") and line 323 ("AC/RAM/scheme/process/engine/**host CPU utilization** checks
at **1 s**"). The contract pins `power_settings_sha256` without a separate
hash cadence; its 1 s host period and 3 s maximum host gap are unchanged.

The 5 s discovery interval trades discovery latency for fewer expensive
enumerations. Using the supplied owner timings, an enumeration iteration is
about 0.72 s enumeration + 0.81 s counter reads + 0.317 s AC/GUID/RAM/process
work = **1.85 s**, before JSON/loop overhead and new-counter construction
(0.16 s for all 544). The 1.11 s settings export runs separately. These are
budget estimates, not measured timings of the new script. Work is paced to
about 1 s between starts when faster, with no extra sleep after a slow loop.

Owner review: run the **60 s host-smoke** command after a reboot and report
startup offset, count, gaps and failure/verdict. The registered maximum host
gap remains **3.0 s**. The historical approximately 40-sample expectation is
not an acceptance threshold: the supplied hands-off loaded smoke had 33 rows
and a maximum gap of 1.696 s. See the [hardware table](../results/run8c-gate4c.md#owner-provided-hardware-context-fake-labelled-smoke--exploratory-only).
Those older observations do not verify the current activity-enabled sampler.
Rebuild runner manifests only after the deny list is final and review is complete.

Paste back after **each** command: exit code, sample count, max/tail gaps,
failure and verdict, output directory and the smoke JSON. For a host failure,
include the relevant raw host lines (review process paths before sharing).
`BUFFERED_DELIVERY`, `STALL`, `SILENT` and `FAILED` all stop the procedure.

## 4. L8 sessions and baseline binding

Each L8 session now automatically runs the separate **report-only
`perf-prefill-v1`** subrun after its two decode runs and their idle diagnostics.
It resets/unloads and repeats the same preflight and 90 s decode wake/stability
procedure, then W01..W10 prefill warm-up (first three consecutive available
fresh-token rates with sample CV <=5%, at most ten requests), then L1..L5.
All prefill generation uses num_predict=40. The pinned prompt construction
matches the registered 61,761-byte measured manifest and `1bf95dab...1a754`.
The prompt data file and implementation are included in the runner manifest,
now **23 file hashes** (Prompt A had 21, Gate 4b had 20, Gate 4 had 17); regenerate it before any runs.

Keep `prefill.json` and its journal. Rates are labelled **UNVERIFIED**, fully
cached inputs are N/A, and missing/invalid cached counts have no fresh-token
rate. Failed preparation/warm-up leaves this arm INCOMPLETE and does not erase
a valid decode outcome. The L8 aggregate reports coverage separately for all
five sessions, with missing/duplicate subruns INCOMPLETE. Prefill never changes
R, B, decode CV, the L8 verdict, L9, or L10. No prefill gate is established.
Paste the prefill status, issues, all raw counters/durations/cache fractions,
outputs and stop reasons alongside the decode session report.

Run one session at a time, setting `$session` explicitly to 1, then 2, 3, 4,
5. Use at least three calendar days; each next session starts at least four
hours after the preceding session ends. At least two sessions start after a
reboot and at least two without one. Apply the same schedule to L10. Re-run
the RAM/checklist preparation after each reboot; restore the shell variables
and API key without changing pins or manifests. Do not execute five sessions
in a tight loop.

```powershell
$session = 1 # Change explicitly for each scheduled session, 1 through 5
& $py scripts\perf\l8.py run --session $session --contract "$work\l8-contract.json" --manifest "$work\l8-manifest.json" --out-root "$work\l8" --ollama-exe $ollamaExe
$l8Exit = $LASTEXITCODE
"L8 session $session exit: $l8Exit"
```

Each invocation makes two independent runs. After all five complete:

```powershell
& $py scripts\perf\l8.py aggregate --l8-dir "$work\l8" --contract "$work\l8-contract.json" --manifest "$work\l8-manifest.json" --out "$work\l8-binding.json"
if ($LASTEXITCODE -ne 0) { throw 'L8 did not PASS; stop before L9/L10' }
```

L8 is measurement-only: its embedded `record` has `propose=false`; importing
it would store an exit-2 `contract_unbound` record with no case. Do not import
L8 as a proposal. B is derived from the 30 attempt rates, never supplied by a
flag. Keep every hash-listed L8 run file at the same relative path.

Paste back after each session: exit, output directory, `session.json`, each
run's decision/infra/preflight and rates, loaded residency/memory, and printed
hashes. After aggregate: complete binding/report, verdict, B and provenance
hash, plus unresolved prefill coverage. Stop on an invalid session or any
aggregate result other than PASS and obtain a recorded disposition.

## 5. L9 gross, then L9 sensitivity

Gross candidates now use `observe-dose` followed by `l9-candidates --kind
gross`. Finish L8 and retain its hash-listed files first. Before each
observation, the **owner** must already have loaded the pinned model at the
stated dose and configured/recorded the memory-clock setting. Neither command
loads a model or sends a generation request. `ollama ps` cannot independently
prove the requested num_gpu option; the dose and clock are explicit owner
declarations, while residency is captured from actual CLI text before/after
the GPU loop. No pilot residency or memory point is supplied as a default.

Run the following separately for 24, then 16, then 8, reloading at the selected
dose using the owner's approved procedure each time. Choose and record the
observation duration; it has no default. Commands write only new observation
files under `scratchpad/`, label them as observations, retain GPU/raw CLI data,
and refuse unreadable/changed residency or invalid coverage with exit 2.

```powershell
$dose = 24 # Repeat explicitly for 16 and 8 after loading each dose
$confirmation = Read-Host "Model already loaded at num_gpu=$dose? Type loaded-at-$dose"
if ($confirmation -ne "loaded-at-$dose") { throw 'Owner dose declaration required' }
$durationText = Read-Host 'Observation duration in seconds (required owner decision)'
$clockText = Read-Host 'Configured memory clock in MHz (required owner declaration)'
if ([string]::IsNullOrWhiteSpace($durationText) -or [string]::IsNullOrWhiteSpace($clockText)) { throw 'No defaults are supplied' }
$duration = [double]$durationText
$memoryClock = [int]$clockText
& $py scripts\perf\setup.py observe-dose --binding "$work\l8-binding.json" --l8-dir "$work\l8" --num-gpu $dose --seconds $duration --memory-clock-mhz $memoryClock --out "$work\dose-$dose-observation.json"
if ($LASTEXITCODE -ne 0) { throw 'Observation invalid; retain it and report before retrying' }
```

Paste back after each observation: owner dose/clock declaration, duration,
CLI text, GPU samples/gaps, extrema and file hash. Review the whole-GPU memory
spread before choosing the margin. Then build exactly three gross candidates:

```powershell
$marginText = Read-Host 'Memory margin in MiB (required owner decision, no default)'
if ([string]::IsNullOrWhiteSpace($marginText)) { throw 'An explicit margin is required' }
$margin = [int]$marginText
& $py scripts\perf\setup.py l9-candidates --kind gross --binding "$work\l8-binding.json" --l8-dir "$work\l8" --observation "$work\dose-24-observation.json" --observation "$work\dose-16-observation.json" --observation "$work\dose-8-observation.json" --memory-margin-mib $margin --out "$work\candidates-gross.json"
if ($LASTEXITCODE -ne 0) { throw 'Candidate binding refused' }
```

The builder verifies the L8 file hashes, preserves frozen B and provenance,
prints each observed range/spread and freezes `[min-m, max+m]` with no clamping.
It records the margin, observation hashes and binding hash in the candidate
manifest. Exact CLI split/size uses `ollama-ps-text/v1:`. Doses 24/16/8 have
severity_order 1/2/3; control -1 is excluded. Candidates must pass
`verify_candidates`; review and commit/approve their append-only manifest
before calibration/detection, as required by pre-registration lines 656-658.
`fake-candidates` remains dry-run only and must never supply real candidates.

**L9 sensitivity remains INCOMPLETE: no bound candidate.** The pre-registration
requires a further approved exploratory probe and new registration before
sensitivity candidates can be bound. Do not run gross doses as sensitivity or
fabricate a sensitivity manifest. Gross success cannot substitute for it.

After owner review, gross only:

```powershell
$kind = 'gross'
$runner = 'scripts\perf\l9_gross.py'
$candidates = "$work\candidates-gross.json"
$manifest = "$work\l9-gross-manifest.json"
$l9Root = "$work\l9-gross"
& $py scripts\perf\setup.py manifest --experiment L9-gross --binding "$work\l8-binding.json" --candidates $candidates --out $manifest
if ($LASTEXITCODE -ne 0) { throw 'L9 manifest failed' }
$doses = @((Get-Content -Raw $candidates | ConvertFrom-Json).candidates | Where-Object kind -eq 'gross' | Sort-Object severity_order)
foreach ($dose in $doses) {
    foreach ($pair in 1..5) {
        & $py $runner calibrate --dose $dose.name --pair $pair --candidates $candidates --binding "$work\l8-binding.json" --l8-dir "$work\l8" --manifest $manifest --out-root $l9Root --ollama-exe $ollamaExe
        if ($LASTEXITCODE -ne 0) { throw "Invalid calibration $($dose.name) pair $pair" }
    }
}
foreach ($round in 1..5) {
    & $py $runner detect --round $round --candidates $candidates --binding "$work\l8-binding.json" --l8-dir "$work\l8" --manifest $manifest --out-root $l9Root --ollama-exe $ollamaExe
    $detectExit = $LASTEXITCODE
    "Detection round $round exit: $detectExit"
    if ($detectExit -eq 2) { throw 'INCOMPLETE detection; report before any retry' }
}
& $py $runner aggregate --l9-dir $l9Root --candidates $candidates --binding "$work\l8-binding.json" --l8-dir "$work\l8" --manifest $manifest --out "$work\l9-gross-report.json"
"L9 gross aggregate exit: $LASTEXITCODE"
```

Run each pair/round only when the checklist still holds. Calibration order is
BC, CB, BC, CB, BC; the runner chooses it. Detection is control-before,
ordered doses, control-after. Exit 1 during detection can be an expected
injection catch; inspect the dose result. A residency-only block is not a
decode catch. Control drift over 3% or an infrastructure-invalid slot makes
the dose row INCOMPLETE. Sensitivity with no bound candidate stays INCOMPLETE.

Paste back after each pair/round: command identity, exit, directory, pair or
round JSON, control rates, dose reasons/outcomes and printed hashes. After
each aggregate: full report including calibration eligibility, caught counts,
control drift, verdict and problems. Pause for reviewer assessment before
L10; sensitivity remains INCOMPLETE until separately registered and bound.

## 6. L10 and the first proposal

```powershell
& $py scripts\perf\setup.py manifest --experiment L10 --binding "$work\l8-binding.json" --out "$work\l10-manifest.json"
if ($LASTEXITCODE -ne 0) { throw 'L10 manifest failed' }
$session = 1 # Schedule separately as in L8; repeat explicitly for 2 through 5
& $py scripts\perf\l10.py run --session $session --binding "$work\l8-binding.json" --l8-dir "$work\l8" --manifest "$work\l10-manifest.json" --out-root "$work\l10" --ollama-exe $ollamaExe
"L10 session $session exit: $LASTEXITCODE"
# Only after all five sessions, each with four slots:
& $py scripts\perf\l10.py aggregate --l10-dir "$work\l10" --binding "$work\l8-binding.json" --l8-dir "$work\l8" --manifest "$work\l10-manifest.json" --out "$work\l10-report.json"
"L10 aggregate exit: $LASTEXITCODE"
```

Paste back each session as for L8, including all four slot decisions. After
aggregate include the complete report, 20-slot layout, false blocks, exit-2
count, intervals, offsets, schedule and verdict. Missing slots are INCOMPLETE.

Import exactly the **first full frozen-contract run's `proposal_record`**,
normally L9 gross round 1 `control-before.json`, even though import is shown
here at the end. Identify it from the chronology and printed output directory;
do not select a later faster run. Calibration and injected dose runs cannot
propose. Do not also import that run's plain `record`: it has the same evidence
hash. This step imports evidence only and does not run a model.

```powershell
$firstRunPath = Read-Host 'Exact first frozen-contract full-run JSON path from the run log'
$firstRun = Get-Content -Raw -LiteralPath $firstRunPath | ConvertFrom-Json
if ($firstRun.fake -or -not $firstRun.proposal_record) { throw 'Expected a real full-run proposal_record' }
$proposalPath = "$work\first-proposal.json"
$proposalJson = $firstRun.proposal_record | ConvertTo-Json -Depth 100
[System.IO.File]::WriteAllText($proposalPath, $proposalJson, [System.Text.UTF8Encoding]::new($false))
& $py -m ledger.cli perf record $proposalPath --json
"Proposal import exit: $LASTEXITCODE"
& $py -m ledger.cli perf pending --json
# After explicit owner review, use the returned case id:
# & $py -m ledger.cli perf show <case_id> --json
# & $py -m ledger.cli perf promote <case_id> --expected 'Reviewed frozen performance contract' --reason 'Owner reviewed Run 8C evidence and provenance'
```

Paste back: source path and chronology, contract/evidence/artifact/provenance
hashes, import response including decision and case id, pending response.
Keep the journal files at their `file://` artifact locations. HTTP 409 can mean
duplicate evidence or an existing pending/promoted case; inspect it instead
of editing hashes or submitting another proposal.

The API refuses the fixed fake-server model digest or `FAKE-DRY-RUN` Ollama
version even if someone removes the dry-run artifact marker. This is an exact
identity refusal, not authentication of physical provenance; deliberately
rewritten synthetic pins are still invented data and must never be imported
as real evidence.

## Exit meanings, stopping and resuming

| Context | 0 | 1 | 2 |
|---|---|---|---|
| Smoke | OK | unused | Any non-OK verdict; stop |
| L8 session / L9 calibration | Valid | unused | Invalid/incomplete; stop |
| Bound full run / detection | Passed | Performance/residency block; inspect | Infrastructure/guards invalid; incomplete |
| Aggregate | PASS | KILL | AMBER, INCOMPLETE or NOT_ESTABLISHED; read verdict |
| Import CLI | Decision passed | Decision blocked | Decision invalid/unbound or CLI/input error |

INCOMPLETE means the prescribed evidence is missing or invalid. It is not a
PASS, an injected catch, or a negative performance finding. KILL is the
registered stopping verdict; AMBER needs review; NOT_ESTABLISHED means the
injection did not establish the required qualification. Read the report,
not just its process exit code.

Use Ctrl+C to stop the foreground owner command. It may leave a partial
timestamped output directory; it is not a completed session. Inspect child
processes before resuming and stop only sampler processes belonging to that
interrupted command. Do not kill required control services or unrelated work.
Preserve the partial directory and logs. Resume at the next unexecuted
command only if its predecessor completed and the checklist/schedule still
holds. There is no mid-session/slot resume flag. A retry creates duplicate
session/pair/round identifiers which aggregates refuse. Report invalid or
partial runs and obtain a documented disposition before retrying; never
silently delete, select or replace runs. Keep excluded outputs in a separate
review archive outside aggregate roots. No automatic retry is authorized by
this runbook. Do not unfreeze B, alter candidate files, or regenerate manifests
to rescue a failing run. Record the reason and reviewer decision.
