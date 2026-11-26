# Run 9 Linux owner procedure (Amendment 5)

**Procedure only. L8, L9 and L10 are NOT MEASURED.** Every command below is
owner-run on the Ubuntu partition. Smoke and rehearsal outputs are FAKE-labelled
and never evidence. The registration is `docs/results/perf-gate-amendment-5-linux.md`
(A5) over the pre-registration; where this runbook and A5 disagree, A5 wins.

Hands-off rule (unchanged): once a smoke, rehearsal or measurement starts, no
keyboard or mouse input, no screenshots, the Claude app closed, nothing else on
the GPU. Answer checklists before collection starts.

## 0. Once per machine (before the campaign)

```bash
cd ~/projects/Ledger
uv sync --frozen --extra server --group dev
PY="uv run --frozen --extra server python"
WORK=~/projects/Ledger/scratchpad/run9     # one campaign, one directory; keep it across sessions
mkdir -p "$WORK"
# A5 4.4 (P4): hold the kernel-module packages and the kernel, or preflight refuses after an upgrade.
sudo apt-mark hold nvidia-driver-595-open linux-modules-nvidia-595-open-7.0.0-43-generic \
  linux-modules-nvidia-595-open-generic-hwe-26.04 linux-image-generic-hwe-26.04
apt-mark showhold
# A5 4.2: preflight reads the server's logged settings with journalctl; you must be in adm or systemd-journal.
id -nG | tr ' ' '\n' | grep -xE 'adm|systemd-journal'
```

If the last command prints nothing, add yourself to `systemd-journal`
(`sudo usermod -aG systemd-journal "$USER"`) and log out and in again.

## 1. Every session, before anything else

```bash
cd ~/projects/Ledger; PY="uv run --frozen --extra server python"; WORK=~/projects/Ledger/scratchpad/run9
sudo systemctl stop auto-power-profile.timer nvidia-powerd.service     # A5 4.5 rule 3 and rule 4
systemctl is-active auto-power-profile.timer nvidia-powerd.service     # must print: inactive / inactive
cat /sys/class/power_supply/ACAD/online                                 # must print 1 (on AC)
powerprofilesctl get                                                    # must print balanced
cat /sys/firmware/acpi/platform_profile                                 # must print balanced-performance
uname -r                                                                # must print 7.0.0-43-generic
systemctl is-active ollama && curl -s http://127.0.0.1:11434/api/version   # {"version":"0.40.16"}
```

If the profile pair is wrong, set it and **read it back** (A5 4.5: a write does
not always take): `powerprofilesctl set balanced`, then
`echo balanced-performance | sudo tee /sys/firmware/acpi/platform_profile`, then
the two read commands again. Both units are enabled, so after **every reboot**
the `stop` line is needed again.

After the session: `sudo systemctl start auto-power-profile.timer nvidia-powerd.service`.

## 2. Build the Linux deny list (once, before manifests)

A5 4.8: the agent does not write this list. Take two snapshots: one with your
usual apps open and one after closing everything optional.

```bash
$PY scripts/perf/setup.py linux-processes --out "$WORK/processes-open.json"
# close optional apps (browsers, Electron apps, Discord, editors, the Claude app), then:
$PY scripts/perf/setup.py linux-processes --out "$WORK/processes-closed.json"
python3 - "$WORK/processes-open.json" "$WORK/processes-closed.json" <<'PY'
import json, sys
opened, closed = (json.load(open(p))["processes"] for p in sys.argv[1:])
gone = [p for p in opened if p not in closed]
print(json.dumps(gone, indent=2))   # candidates: the apps you closed
PY
```

Edit `src/ledger/perf_closed_processes_linux.json`: one entry per app you want
refused, `{"application": ..., "exe_basename": ..., "comm": ..., "verification": "OBSERVED <date> linux-processes"}`,
copying both names exactly as listed (matching is case-sensitive). Set
`"status": "OWNER_REVIEWED"`. `ollama*`, `llama-server` and the runner's own
process tree can never be denied; the loader refuses them. Real sessions refuse
while the status is `PROPOSED`.

## 3. Host smoke, first thing after every reboot (A5 4.5, 4.7, 4.8)

Run it twice: model absent, then model loaded (loading is metadata-only, no prompt).

```bash
$PY scripts/perf/setup.py host-smoke --seconds 60 --out-root "$WORK/smoke"; echo "exit $?"
curl -s http://127.0.0.1:11434/api/generate -d '{"model":"ledger-judge-qwen3-4b-8k","keep_alive":"10m"}' >/dev/null
$PY scripts/perf/setup.py host-smoke --seconds 60 --out-root "$WORK/smoke"; echo "exit $?"
curl -s http://127.0.0.1:11434/api/generate -d '{"model":"ledger-judge-qwen3-4b-8k","keep_alive":0}' >/dev/null
```

Paste back, from each run: the two channel lines, `nvidia_powerd_state_vs_cgroup`
(A5 4.5 rule 2 left the powerd source TO BE MEASURED: the sampler reads systemd's
`ActiveState` over D-Bus and records the cgroup candidate beside it),
`power_profile`, `platform_profile`, `idle_input_readable`, `errors`, and
`gpu_processes`. In the loaded run `llama-server` must show `is_ollama: [true]`;
`[null]` means its control group could not be read (A5 4.8, TO BE MEASURED). If
a `null` appears, **stop**: every run would end `gpu_process_identity_unreadable`
and the rule needs an amendment ruling, not a code change.

## 4. GPU smoke (A5 4.12, 4.5 rule 3)

```bash
$PY scripts/perf/setup.py gpu-smoke --seconds 60 --out-root "$WORK/smoke"; echo "exit $?"
```

Expect `enforced power limit seen: [60.0]`. Paste every `named reason` line.
If `nvidia-smi` refuses a field name, the GPU channel fails at once (the named
reason query names are UNVERIFIED on 595.99.02); report the error, do not
measure. Any `disagree` count above 0 is a finding to report, not to fix.

## 5. Pins and contract, before the rehearsals (A5 10.5)

A5 10.5 builds capture-pins and the contract on the ported code **before** the
rehearsals: the Linux power-settings hash (A5 4.5 rule 5) and the process
allowlist (A5 4.8) exist only as owner pins, so a real Linux rehearsal runs on
this contract (`rehearse --contract`) and refuses without it.

```bash
curl -s http://127.0.0.1:11434/api/show -d '{"model":"ledger-judge-qwen3-4b-8k"}' > "$WORK/show.json"
echo '["gnome-shell"]' > "$WORK/allow.json"    # exactly the non-Ollama names step 3 showed
$PY scripts/perf/setup.py capture-pins --model-export-json "$WORK/show.json" \
  --performance-mode balanced-performance --process-allowlist "$WORK/allow.json" \
  --cuda-guard-reference "pending: O6 rehearsal (A5 4.9) not yet run" \
  --out "$WORK/pins.json"
$PY scripts/perf/setup.py l8-contract --pins "$WORK/pins.json" --out "$WORK/l8-contract.json"
```

`capture-pins` refuses unless AC is on, powerd and the timer are inactive, the
declared mode equals the platform profile, and `/api/tags` equals the A5 4.3
table; it also writes `pins.record.json` with everything it read.

## 6. Rehearsals (never evidence)

```bash
$PY scripts/perf/setup.py rehearse --dry-run --short          # synthetic; must print COMPLETED_NOT_EVIDENCE
$PY scripts/perf/setup.py rehearse --short --contract "$WORK/l8-contract.json" --out-root "$WORK/rehearsals"
$PY scripts/perf/setup.py rehearse --short --foreign-workload 2 --contract "$WORK/l8-contract.json" \
  --out-root "$WORK/rehearsals"                               # O6, below
```

At the checklist, answer the fan/performance-mode question with the mode itself
(`balanced-performance`), not `yes`. Claude desktop must be fully quit: the
deny list refuses `claude-desktop`, `cowork-linux-helper` and
`chrome_crashpad_handler`.

**O6 (A5 4.9, your condition):** the third command pauses before scored request
2 and asks you to start a foreign GPU workload. Use any CUDA program that is not
Ollama (for example a short PyTorch loop from the Crucible environment); the
choice is yours and is not specified by A5. Start it, press Enter, stop it after
the rehearsal ends. The run is expected to end exit 2. Paste the
`O6 foreign-workload outcome` line: `shown: true` with `unexpected_gpu_process`
(and `competing_gpu_load` if pmon reported a numeric `sm`) is the demonstration.
Until it is shown, every report states the guard is qualified and incomplete.

Also from each real rehearsal paste `meta.waits.vram_settle.seconds` from
`rehearsal.json`: A5 4.10 asks for the post-unload transient over at least ten
unloads (rehearsals plus the first L8 runs).

### 6b. Re-pin with the O6 reference, then the manifest

```bash
$PY scripts/perf/setup.py capture-pins --model-export-json "$WORK/show.json" \
  --performance-mode balanced-performance --process-allowlist "$WORK/allow.json" \
  --cuda-guard-reference "qualified incomplete guard: A5 4.9, O6 rehearsal <rehearsal dir>" \
  --out "$WORK/pins.json"
$PY scripts/perf/setup.py l8-contract --pins "$WORK/pins.json" --out "$WORK/l8-contract.json"
$PY scripts/perf/setup.py manifest --experiment L8 --contract "$WORK/l8-contract.json" --out "$WORK/l8-manifest.json"
```

Placeholder you must edit: `<rehearsal dir>` (the O6 rehearsal's folder). A
later edit to any runner file or the deny list invalidates the manifest:
rebuild only between experiments.

## 7. L8 sessions

```bash
$PY scripts/perf/l8.py run --session 1 --contract "$WORK/l8-contract.json" \
  --manifest "$WORK/l8-manifest.json" --out-root "$WORK/l8-runs"
```

Five sessions (`--session 1` to `5`), at least three calendar days, at least
four hours apart, at least two straight after a reboot (do steps 1 and 3 first)
and at least two not. Every session: step 1 before, units started again after.
When all five exist:

```bash
$PY scripts/perf/l8.py aggregate --l8-dir "$WORK/l8-runs" --out "$WORK/l8-binding.json" \
  --contract "$WORK/l8-contract.json" --manifest "$WORK/l8-manifest.json"
```

## What is still TO BE MEASURED, and where

| A5 | Value | Step |
|---|---|---|
| 4.5 rule 2 | per-sample powerd source (D-Bus vs cgroup) | 3 |
| 4.5 | profile pair persistence over hours | 3, 6, 7 (host channel) |
| 4.8 | `llama-server` control group readable; the one-row load pid | 3 (loaded), 6 |
| 4.9 | foreign workload detection (O6) | 6 |
| 4.10 | post-unload VRAM transient, ten unloads | 6, 7 |
| 4.12 | named reason fields vs mask | 4 |
