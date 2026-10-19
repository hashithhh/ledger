# Run 8C owner procedure

**Procedure only. L8, L9 and L10 are NOT MEASURED.** These commands are for a
later owner run; writing this runbook executed none of them. Use PowerShell
from `D:\PROJECTS\Ledger`. Finish review and the owner's full non-slow suite
before creating manifests. Any later runner/library edit invalidates those
manifests; do not rehash halfway through an experiment to hide a change.

## 1. Services and working directory

Keep Ledger and Postgres running throughout. Use the deployment already chosen
by the owner. For the repository's Compose deployment, these are the exact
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

## 2. Close apps, check RAM, and prepare owner inputs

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
$ollamaExe = (Get-Command ollama.exe -ErrorAction Stop).Source
$ollamaExe
New-Item -ItemType Directory -Force scratchpad\run8c | Out-Null
$work = (Resolve-Path scratchpad\run8c).Path
```

`$ollamaExe` must be the exact **server** executable path. Review it against the
running server; a CLI shim is insufficient. No capture-pins command exists.
Before setup, provide `$work\pins.json` with **exactly** these five keys:
`model_export_sha256`, `power_settings_sha256`, `performance_mode`,
`process_allowlist` (an array of exact lowercase executable paths), and
`cuda_guard_reference`. The export hash is `document_sha256` of the complete
`/api/show` JSON for `ledger-judge-qwen3-4b-8k`. The power hash is SHA-256 of
UTF-8 `powercfg /qh SCHEME_CURRENT` lines joined by LF without a final newline,
matching the host sampler. The following metadata-only recipe computes the
two hashes; supply the reviewed mode, process paths and CUDA qualification
before proceeding:

```powershell
$env:RUN8C_PERFORMANCE_MODE = Read-Host 'Exact reviewed performance mode'
$env:RUN8C_PROCESS_ALLOWLIST = Read-Host 'Reviewed lowercase executable paths as a JSON array'
$env:RUN8C_CUDA_REFERENCE = Read-Host 'Approved CUDA coverage/qualification reference'
@'
import hashlib, json, os, subprocess
from pathlib import Path
import httpx
from ledger.perf_evidence import document_sha256
show = httpx.post('http://127.0.0.1:11434/api/show', json={'model': 'ledger-judge-qwen3-4b-8k'}, timeout=10)
show.raise_for_status()
power = subprocess.run(['powercfg', '/qh', 'SCHEME_CURRENT'], capture_output=True, text=True, check=True).stdout
pins = {
    'model_export_sha256': document_sha256(show.json()),
    'power_settings_sha256': hashlib.sha256('\n'.join(power.splitlines()).encode('utf-8')).hexdigest(),
    'performance_mode': os.environ['RUN8C_PERFORMANCE_MODE'],
    'process_allowlist': json.loads(os.environ['RUN8C_PROCESS_ALLOWLIST']),
    'cuda_guard_reference': os.environ['RUN8C_CUDA_REFERENCE'],
}
Path('scratchpad/run8c/pins.json').write_text(json.dumps(pins, indent=2) + '\n', encoding='utf-8')
'@ | & $py -
if ($LASTEXITCODE -ne 0) { throw 'Pin capture failed' }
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

## 3. GPU smoke, then host smoke

```powershell
& $py scripts\perf\setup.py gpu-smoke --seconds 60 --out-root "$work\smoke"
$gpuSmokeExit = $LASTEXITCODE
if ($gpuSmokeExit -ne 0) { throw "GPU smoke failed: $gpuSmokeExit" }
& $py scripts\perf\setup.py host-smoke --seconds 60 --ollama-exe $ollamaExe --out-root "$work\smoke"
$hostSmokeExit = $LASTEXITCODE
if ($hostSmokeExit -ne 0) { throw "Host smoke failed: $hostSmokeExit" }
```

These launch real sampler processes only, with no inference and no scoring.
Their files are FAKE-labelled diagnostics, refused by `/v1/perf/records`.
GPU maximum gap is 2 s; host maximum gap is 3 s. Host errors or unreadable
AC/scheme/power hash/RAM/CPU/counters fail the check. Review the host JSONL's
process identities and engines as well. An OK idle smoke does not verify
under-load cadence, the measurement watchdog, or Ollama transport.

Paste back after **each** command: exit code, sample count, max/tail gaps,
failure and verdict, output directory and the smoke JSON. For a host failure,
include the relevant raw host lines (review process paths before sharing).
`BUFFERED_DELIVERY`, `STALL`, `SILENT` and `FAILED` all stop the procedure.

## 4. L8 sessions and baseline binding

**Current completeness blocker:** the registered report-only `perf-prefill-v1`
subrun is not implemented. Resolve its execution with the reviewer before
claiming complete preregistered L8 coverage. Do not silently omit it.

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

No real candidate-generation command exists. Obtain owner-reviewed
`$work\candidates-gross.json` and `$work\candidates-sensitivity.json` first.
Each uses `format: ledger-perf-l9-candidates/v1`, `registration_commit` from
the bound contract, and `candidates`: entries with `name`, `kind` (`gross`
or `sensitivity`), integer `severity_order`, and a hash-valid
`contract_snapshot`. Candidates retain frozen B/binding and may change only
the allowed injection fields and memory clock. Per-dose residency and loaded
memory intervals must already be bound; do not guess them. `fake-candidates`
is exclusively for dry runs and cannot provide real candidates.

For gross, execute the block with `$kind = 'gross'`. Only after review,
execute it again with `$kind = 'sensitivity'`. There must be exactly one
output per pair/round, and the manifests must pin the approved candidate files.

```powershell
$kind = 'gross' # Then 'sensitivity', in a separate reviewed step
$experiment = "L9-$kind"
$runner = "scripts\perf\l9_$kind.py"
$candidates = "$work\candidates-$kind.json"
$manifest = "$work\l9-$kind-manifest.json"
$l9Root = "$work\l9-$kind"
& $py scripts\perf\setup.py manifest --experiment $experiment --binding "$work\l8-binding.json" --candidates $candidates --out $manifest
if ($LASTEXITCODE -ne 0) { throw 'L9 manifest failed' }
$doses = @((Get-Content -Raw $candidates | ConvertFrom-Json).candidates | Where-Object kind -eq $kind | Sort-Object severity_order)
if ($doses.Count -eq 0) { throw 'INCOMPLETE: no bound candidate; report and stop this arm' }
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
& $py $runner aggregate --l9-dir $l9Root --candidates $candidates --binding "$work\l8-binding.json" --l8-dir "$work\l8" --manifest $manifest --out "$work\l9-$kind-report.json"
"L9 $kind aggregate exit: $LASTEXITCODE"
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
moving between gross and sensitivity and before L10.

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
