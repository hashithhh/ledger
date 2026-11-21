# Perf gate Linux port audit - 2026-11-11

Status: **AUDIT ONLY.** Written against `07d59ae` plus the uncommitted Option A
revert on `perf-gate-build`. No perf code was changed, nothing was ported, and
no measurement, sampler, Ollama call or GPU query was run. The only
`nvidia-smi` invocations were help text (`--help`, `--help-query-gpu`,
`--help-query-compute-apps`, `pmon -h`). **L8/L9/L10: NOT MEASURED.** This
document is input for a Linux amendment; it is not the amendment and registers
nothing.

"Registered" below means stated in the approved text
`docs/results/perf-gate-preregistration.md` (cited as `prereg:<line>`).
"Build parameter" means a runner choice the registration does not state.

## 0. This machine, read without touching the GPU

| Fact | Value | How read |
|---|---|---|
| OS / kernel | Ubuntu 26.04.1 LTS, 7.0.0-43-generic | `/etc/os-release`, `uname -r` |
| Session | Wayland, GNOME Shell 50.1 (`XDG_SESSION_TYPE=wayland`, `XDG_CURRENT_DESKTOP=ubuntu:GNOME`) | environment, `gnome-shell --version` |
| Machine | Acer Nitro ANV15-41; `acer_wmi` loaded | `/sys/class/dmi/id/`, `lsmod` |
| NVIDIA driver | 595.99.02, "NVIDIA UNIX Open Kernel Module" (`nvidia-driver-595-open`) | `/proc/driver/nvidia/version`, `dpkg -l` |
| Power profile daemon | `balanced` | `powerprofilesctl get` |
| ACPI platform profile | `balanced-performance`; choices `low-power quiet balanced balanced-performance performance` | `/sys/firmware/acpi/platform_profile`, `_choices` |
| CPU frequency | driver `amd-pstate-epp`, governor `powersave`, EPP `balance_performance` | `/sys/devices/system/cpu/cpufreq/policy0/` |
| AC | `ACAD` type Mains, `online=1`; battery `BAT1` | `/sys/class/power_supply/` |
| `nvidia-powerd` | active | `systemctl is-active` |
| Ollama | not installed: no binary on PATH, no `ollama.service`, nothing listening on 11434 | `which`, `systemctl is-enabled`, `ss -ltn` |
| RAM at time of reading | MemAvailable 7.96 GiB, MemFree 3.82 GiB of 14.4 GiB | `/proc/meminfo` |

The registered driver is 595.97 (`prereg:320`, `perf_contract.py:171`); this
machine runs 595.99.02. Whether this is the registered laptop's GPU was not
queried.

## 1. Windows dependencies in the perf path

### 1.1 Host sampler (`src/ledger/perf_loop.py`)

The host channel is one PowerShell process. Every item in this table has to be
replaced; none of it runs on Linux.

| Where | What it does | Registered? |
|---|---|---|
| `perf_loop.py:272-276` | Builds `powershell.exe -NoProfile -NonInteractive -EncodedCommand <UTF-16LE base64>` | Build parameter. `prereg:110` says the owner runs scripts "in his own PowerShell" |
| `perf_loop.py:82-89`, `:153` | `powercfg /getactivescheme`, extracts the scheme GUID every iteration | Registered: active scheme GUID, `prereg:316` |
| `perf_loop.py:177-185` | `powercfg /qh SCHEME_CURRENT`, SHA-256 of the text; refreshed at start and on GUID change | Registered: "export/hash scheme settings too", `prereg:316` |
| `perf_loop.py:78-81` | `Hash-Text` normalises CRLF to LF before hashing | Build parameter |
| `perf_loop.py:151-152` | `Get-CimInstance root\wmi BatteryStatus`, `PowerOnline` as `ac_online` | Registered: AC online throughout, `prereg:316` |
| `perf_loop.py:154-155` | `Win32_OperatingSystem.FreePhysicalMemory` as `free_ram_gib` | Registered: available RAM at least 3 GiB, `prereg:317` |
| `perf_loop.py:135`, `:211-213` | .NET `PerformanceCounter` `Processor \ % Processor Time \ _Total` | Registered as record-only host CPU, `prereg:323` |
| `perf_loop.py:133`, `:189-210`, `:221-252` | .NET `PerformanceCounter` category `GPU Engine`, counter `Utilization Percentage`, per instance; instance names parsed with `pid_(\d+)_.*engtype_(.+)$` (`:231`); summed per process and engine | Registered: non-Ollama engine utilisation over 5% in two successive 1 s samples, `prereg:337-341`; "Windows GPU Engine counter mapping", `prereg:333` |
| `perf_loop.py:159-161`, `:233-244` | `Get-Process` snapshot; executable path per GPU PID, lower-cased; `unresolved-pid:<n>` when unreadable | Registered: process identities and allowlist, `prereg:332-333`, `:337-338` |
| `perf_loop.py:248` | `is_ollama` is a case-insensitive path comparison with `--ollama-exe` | Build parameter |
| `perf_loop.py:99-131`, `:162-176` | `Add-Type` C# P/Invoke into `user32.dll`: `GetLastInputInfo` (idle input seconds), `GetForegroundWindow` and `GetWindowThreadProcessId` (foreground process name, printable ASCII only) | Not registered. Report-only, kept out of `HostSample` and every decision (`perf_loop.py:18-19`, `:347-351`) |
| `perf_loop.py:262-263` | 1 s loop cadence | Registered: host checks at 1 s, `prereg:323` |
| `perf_loop.py:64`, `:90` | GPU engine instance rediscovery every 5 s | Build parameter (`perf_loop.py:64` says so) |
| `perf_loop.py:735-739` | Host smoke requires a GUID-shaped scheme and a 64-hex settings hash | Build parameter, but it hard-codes the Windows identity shape |

The task brief lists `Get-Counter`. The code does not use that cmdlet; it uses
the .NET `PerformanceCounter` classes directly. The dependency on the Windows
`GPU Engine` counter set is the same.

`parse_host_line` (`perf_loop.py:347-391`) is platform-neutral: it only needs
one JSON object per line with the keys in `HOST_KEYS` (`:330-343`) and
optionally `ACTIVITY_KEYS` (`:344`). A Linux sampler that emits the same keys
can reuse it and the whole decision core unchanged.

### 1.2 Other Windows-only command paths

| Where | What it does | Registered? |
|---|---|---|
| `perf_telemetry.py:211-232`, invoked at `:250` | Conditions snapshot through `powershell.exe`: boot time, `Get-Process ollama*` with start times, `Win32_Battery.BatteryStatus`, `powercfg /getactivescheme` | Record-only extras (`perf_telemetry.py:192`); reboot and app state are session records, `prereg:578-579` |
| `perf_preflight.py:52-57`, `:173-183` | Process-name snapshot through `powershell.exe` (`Get-Process`, `ProcessName`) for the deny list | Build parameter (`perf_preflight.py:46`) |
| `perf_owner_setup.py:43-58`, `:81-84` | `capture-pins`: power settings hash through the same PowerShell `Hash-Text` | Registered item (settings hash), Windows implementation |
| `perf_owner_setup.py:72-76` | Allowlist entries must match `^[a-z]:\\` and be lower-case | Build parameter enforcing Windows paths |

### 1.3 Closed-process deny list

- File: `src/ledger/perf_closed_processes.json`, status `OWNER_REVIEWED`, 11
  entries, all Windows executables (Rainmeter, NitroSense, QuickPanel, Claude,
  ChatGPT Classic, WhatsApp.Root, two Radeon helpers, codex, chrome, msedge).
- Shape rule: every name must match `[A-Za-z0-9_. -]+\.exe`
  (`perf_preflight.py:124-129`). A Linux name cannot pass.
- Ollama may never be denied: any name starting with `ollama`, case-folded, is
  refused (`perf_preflight.py:132-133`).
- Matching rule: case-fold both sides and strip a trailing `.exe`
  (`perf_preflight.py:184-185`); any match refuses the session (`:186-187`).
- Status rule: `PROPOSED` is accepted only for dry runs and rehearsals
  (`perf_preflight.py:134-140`).
- Registered? The file and its rules are a build parameter
  (`perf_preflight.py:46`). The checklist it supports is registered and names
  Windows apps: `prereg:327-333`, repeated in `perf_preflight.py:31-38`.

### 1.4 Power scheme GUID and settings hash

- Contract pin `power_scheme_guid = "7d643745-..."` (`perf_contract.py:175`),
  registered at `prereg:316`.
- Checked at preflight (`perf_preflight.py:284-290`) and on every host sample
  (`perf_gate.py:372-373`). `power_settings_sha256` is checked on every sample
  (`perf_gate.py:374-375`).
- Linux has no power scheme GUID and no `powercfg`. Both the pin and the hash
  need a new definition.

### 1.5 Ollama identity, version and residency

| Where | What it does | Windows-specific? |
|---|---|---|
| `perf_collector.py:288` | Base URL `http://127.0.0.1:11434` | No. Registered at `prereg:147-148` as "native Ollama on Windows, loopback" |
| `perf_preflight.py:144-156`, `perf_collector.py:467-469` | `/api/version` must equal the contract version | No |
| `perf_collector.py:470-475` | `/api/tags` full digest must equal the contract digest | No |
| `perf_protocol.py:205-208`, `:329-336` | `/api/show` export hash | No |
| `perf_protocol.py:338-344`, parser `:213-218` | `ollama --version` client check; the output format is marked UNVERIFIED in the code | CLI found through PATH; no path dependency |
| `perf_collector.py:478-503` | Residency: `/api/ps` plus `ollama ps` CLI text, both required to agree on presence | No; CLI through PATH |
| `perf_collector.py:110-158` | `ollama ps` six-column parser; BOM-tolerant decode at `:123` | No |
| `perf_runners.py:148`, `:858`, `:861` | `--ollama-exe` default `C:\Users\hashi\AppData\Local\Programs\Ollama\ollama.exe` | Yes. Used only to classify GPU processes as Ollama (`perf_loop.py:248`); "never executed" (`perf_loop.py:782`) |
| `docs/runbooks/run8c-owner.md:37-42`, `:52` | Runbook starts `ollama app.exe` (tray app) when absent | Yes. Linux has no tray app in the Ollama Linux documentation |

### 1.6 GPU sampler

- Invocation: `nvidia-smi --query-gpu=<fields> --format=csv --loop-ms=250`
  (`perf_loop.py:67-69`), fields at `perf_telemetry.py:28-38` plus
  `utilization.gpu` (`perf_loop.py:63`). Registered: 250 ms GPU telemetry,
  `prereg:323`.
- Parsing: exact headers with units (`perf_telemetry.py:39-52`, `:111-115`),
  timestamp format `%Y/%m/%d %H:%M:%S.%f` (`:125`), units `MHz`, `W`, `MiB`,
  `%` (`:129-133`, `:147`), hex bitmask (`:135`), `P\d+` state (`:128`).
- Hardware query: `name,driver_version,memory.total,power.default_limit,power.max_limit`
  (`perf_preflight.py:40-44`), parsed at `:332-347`, compared with the contract
  at `perf_gate.py:355-362`. Registered at `prereg:320`.
- Process spawn: `subprocess.Popen` with
  `creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)`
  (`perf_loop.py:279-291`, `perf_telemetry.py:55-66`). Already portable.
- Nothing here is Windows-only as code. What is Windows-derived is the
  evidence: the fixtures under `tests/fixtures/perf/owner-20261016/` are
  Windows captures at driver 595.97, and per-line flushing through a pipe is
  UNVERIFIED even on Windows (`perf_loop.py:38-42`).

### 1.7 Paths, out-root guard, line endings

| Item | Where | Finding |
|---|---|---|
| Out-root guard | `perf_runners.py:86-87`, `:128-131`; `perf_owner_setup.py:177-178` | `pathlib` only. Real runs must write under `<repo>/scratchpad`. Portable as written |
| "output drive" wording | `perf_preflight.py:202` | Cosmetic |
| `D:\` paths | `docs/runbooks/run8c-owner.md:33`, `:35`, `:65`; `.venv\Scripts\python.exe` at `:34`, `:79` | Runbook is PowerShell throughout; it needs a Linux counterpart, not edits in place. Two non-perf runbooks also carry `D:\` paths (`L2-L3-preflight-run6.md:16-17`, `first-push-and-ci.md:220`) |
| Script docstrings | `scripts/perf/setup.py:3-5` | Backslash paths in examples only |
| Output newlines | `perf_runners.py:118-121`, `perf_collector.py:174`, `perf_owner_setup.py:37-40` | All write `encoding="utf-8", newline="\n"`. Nothing to change |
| Input newlines and BOM | `perf_loop.py:301`, `perf_telemetry.py:107`, `perf_collector.py:123` | Tolerate CRLF and BOM. Harmless on Linux |
| Repository attributes | `.gitattributes`: `* text=auto eol=lf`; `tests/fixtures/perf/owner-20261016/.gitattributes` unsets `text` | Fixtures are byte-exact Windows captures and stay frozen |
| Dry-run fake | `perf_fake.py:31`, `:295`, `:302` | The fake answers a `powershell.exe` argv and fabricates a scheme GUID line. Dry runs work on Linux today (the test suite passes here) because nothing real is spawned |
| Tests asserting Windows argv or paths | `tests/test_perf_gate4c.py`, `test_perf_loop.py`, `test_perf_session_setup.py`, `test_perf_host_smoke.py`, `test_perf_telemetry.py`, `test_perf_owner_setup.py`, `test_perf_host_sampler.py` | A port needs Linux counterparts. Which of these are frozen is the owner's list, not mine |

## 2. Linux equivalents

"Verified here" means read on this machine today without touching the GPU.

| Windows source | Linux equivalent | Source | State |
|---|---|---|---|
| `GetLastInputInfo` idle seconds | D-Bus `org.gnome.Mutter.IdleMonitor.GetIdletime` on `/org/gnome/Mutter/IdleMonitor/Core`, milliseconds | Live introspection lists the method; a call returned `(uint64 5,)` | Verified here under Wayland. Upstream interface documentation not fetched: UNVERIFIED citation |
| `GetForegroundWindow` process name | **None available on this session.** See 2.1 | `org.gnome.Shell.Introspect.GetWindows` returned `AccessDenied: GetWindows is not allowed`; `org.gnome.Shell.Eval` returned `(false, '')` | Verified here |
| `powercfg /getactivescheme` GUID | No GUID exists. Candidates: `powerprofilesctl get`; `/sys/firmware/acpi/platform_profile` | `powerprofilesctl(1)` (local man page); kernel documentation "Platform Profile Selection", `userspace-api/sysfs-platform_profile` (fetched 2026-11-11) | Both read here. They disagree in name (`balanced` versus `balanced-performance`), so both layers must be recorded |
| `powercfg /qh` settings hash | Hash of a canonical record of: platform profile, power-profiles-daemon profile, cpufreq driver, governor and EPP, and the GPU power limits | cpufreq sysfs files read here; kernel cpufreq and amd-pstate documentation not fetched: UNVERIFIED citation | Design decision for the amendment. No Linux equivalent of "all scheme settings" exists |
| GPU power limits and draw | `nvidia-smi -q -d POWER`; `power.default_limit`, `power.max_limit`, `power.draw` query fields | `nvidia-smi(1)` local man page, Power section (average and instantaneous draw, requested, enforced, default, min and max limits); field names confirmed in local `--help-query-gpu` | Not run. Values on this GPU under Linux UNVERIFIED |
| Dynamic Boost | `nvidia-powerd` service | `systemctl is-active` says active here | Its effect on limits and draw is UNVERIFIED; NVIDIA driver README not fetched |
| `BatteryStatus.PowerOnline` | `/sys/class/power_supply/ACAD/online` | `sysfs(5)`; read here (`1`, type `Mains`) | Verified here. Kernel `sysfs-class-power` ABI document not fetched: UNVERIFIED citation |
| `FreePhysicalMemory` | `/proc/meminfo` `MemAvailable` | `proc_meminfo(5)`: "An estimate of how much memory is available for starting new applications, without swapping" | Verified here. Equivalence to the Windows counter is a judgement: see 2.2 |
| `% Processor Time _Total` | Delta of the aggregate `cpu` line in `/proc/stat` | `proc_stat(5)` | Standard; not exercised |
| Boot time | `btime` in `/proc/stat` | `proc_stat(5)` | Standard; not exercised |
| `Get-Process` names | `/proc/<pid>/comm` or the basename of `/proc/<pid>/exe` | `proc_pid_comm(5)`, `proc_pid_exe(5)` | See 2.3: `comm` truncates and `exe` needs permission |
| `GPU Engine` per-process utilisation | `nvidia-smi pmon -s um` (per-process `sm`, memory, encoder, decoder) | Local `nvidia-smi pmon -h`: lists "all the compute and graphics processes", interval in whole seconds, default 1, maximum 10; "limited GeForce products ... bare metal Linux" | Not run. Whether this GPU is supported is UNVERIFIED |
| GPU process list and memory | `nvidia-smi --query-compute-apps=pid,process_name,used_gpu_memory --format=csv` | Local `--help-query-compute-apps` lists exactly these fields; `nvidia-smi(1)` says per-process memory is "Not available on Windows when running in WDDM mode" | Not run. Compute contexts only; graphics contexts show as type "G" in the default Processes table |
| `nvidia-smi` loop | Same command line | Local `--help` lists `--query-gpu`, `--format`, `-lms/--loop-ms`; all ten sampled fields and the five hardware fields are in local `--help-query-gpu` | Options verified here. Output values and units on this GPU UNVERIFIED |
| Pipe buffering | `stdbuf -oL nvidia-smi ...` if rows arrive in bursts | `stdbuf(1)`, present at `/usr/bin/stdbuf` | Whether `nvidia-smi` honours it is UNVERIFIED |
| Ollama server | systemd `ollama.service`, user `ollama`, `ExecStart=/usr/bin/ollama serve`; version pinned at install with `curl -fsSL https://ollama.com/install.sh \| OLLAMA_VERSION=<version> sh`; environment through `systemctl edit ollama`; logs through `journalctl -e -u ollama` | Ollama Linux documentation, `docs.ollama.com/linux` (fetched 2026-11-11) | Not installed here. Whether a Linux build of 0.35.1 is published is UNVERIFIED |
| `ollama app.exe` | None | Same page mentions no tray app | The runbook step disappears |
| Driver version | `/proc/driver/nvidia/version`, or the `driver_version` query field | Read here: 595.99.02. Local help marks `driver_version` "Deprecated; use kmd_version instead" | Verified here |

### 2.1 Foreground application under Wayland

This machine runs GNOME on Wayland. Wayland gives an ordinary client no way to
ask which other client has focus, and GNOME closes the two D-Bus routes that
used to answer it: both calls were refused here (table above). X11 tools such
as `xdotool` or `_NET_ACTIVE_WINDOW` only see XWayland clients and are not
installed.

Proposal: **record `foreground_process: null` and `foreground_non_ascii:
false`.** The field is report-only and the parser already accepts null
(`perf_loop.py:357-365`), so no decision path changes. The alternatives are
worse: a GNOME Shell extension that exports the focused window adds an
owner-installed component inside the compositor during measurement, and
switching the session to X11 changes the measured desktop for the sake of a
diagnostic. Idle-input time is unaffected and stays available.

Consequence to state in the amendment: `activity_summary` will always report
an empty `foreground_processes` list (`perf_loop.py:409-411`). Owner activity
is then evidenced by idle time alone.

### 2.2 RAM definition

`MemAvailable` and `MemFree` differed by more than 4 GiB when read (7.96 versus
3.82 GiB). Against the registered 3 GiB floor the choice of counter decides
whether a session starts. The registration says "Available physical RAM"
(`prereg:317`), which points at `MemAvailable`, but the Windows counter it was
written around is `FreePhysicalMemory`. The amendment must name the counter.

### 2.3 Process identity

- `comm` is truncated to 15 characters (`proc_pid_comm(5)`: longer than
  `TASK_COMM_LEN (16)` including the terminator is silently truncated), so the
  deny list and allowlist should use the `exe` basename or full path.
- Reading `/proc/<pid>/exe` of another user's process needs ptrace-read
  permission (`proc_pid_exe(5)`). Ollama's packaged service runs as user
  `ollama`, so a sampler running as the owner may not be able to resolve the
  one path it most needs. Identifying Ollama by the service's main PID and its
  children is the likely alternative. UNVERIFIED until Ollama is installed.
- Which process holds the GPU context (the `serve` process or a runner child)
  on Linux at the pinned version is UNVERIFIED.
- Linux paths are case-sensitive. The lower-casing at `perf_loop.py:238` and
  the lower-case rule at `perf_owner_setup.py:74` must not be carried over.
- The deny list has to be observed on this machine. Translating the Windows
  names is not evidence that those processes exist or matter here.

## 3. What a Linux amendment must change, and what carries over

### 3.1 Must change

| Registered item | Approved text | Why it cannot stand |
|---|---|---|
| Measured server | "native Ollama on Windows", `prereg:147-148` | Different OS, service model and binary |
| Who runs it, and how | Owner's PowerShell, `prereg:110` | Shell |
| Driver pin | 595.97, `prereg:320`; `perf_contract.py:171` | This machine: 595.99.02, open kernel module |
| Power identity | Scheme GUID plus settings hash, `prereg:316`; `perf_contract.py:175` | No GUID, no `powercfg`. Needs a new identity and a new hash definition (section 2) |
| Pre-load VRAM envelope | 400-900 MiB around a 630 MiB Windows idle, `prereg:321`, `:342`; `perf_contract.py:97-98` | Owner reports 12 MiB idle here, gnome-shell 1 MiB. See 3.3 |
| Competing-work signal | Windows GPU Engine counters, over 5% twice, idle maximum 1.4%, `prereg:333`, `:337-341` | Counter set does not exist. The 5% figure was sized against a Windows idle observation |
| Process allowlist and app checklist | `prereg:327-333` | Names Windows applications and Acer UI apps |
| Memory-clock pin | 8,201 MHz from 633 Windows P0 samples, `prereg:399-402`; `perf_contract.py:99` | Windows observation; must be re-observed |
| Throttle-bit allowances | Idle `0x1` allowed in P0 (236 probe samples), SW power cap `0x4`, `prereg:392-398`; `perf_gate.py:430-432` | Same NVML bitmask, Windows-observed behaviour |
| Readable power limits | 60 / 75 W, `prereg:320`; `perf_contract.py:173-174` | Likely the same hardware values, but must be read on Linux; `nvidia-powerd` is active here |
| RAM counter | "Available physical RAM", `prereg:317` | Counter must be named (2.2) |
| Foreign-CUDA statement | WDDM limitations, `prereg:362-371` | Linux exposes per-process compute apps and memory. Any new guard built on that is a new registration, not a port |
| Predictions | Made after the Windows probe, `prereg:628-631` | A Linux amendment needs predictions written before Linux measurement |

Thresholds whose number may survive but whose stated rationale is a Windows
probe, so each needs either a Linux observation or an explicit "carried
unchanged" decision:

- GPU gap limit 2 s and 1% budget, from an observed 1.69 s maximum (`prereg:324`).
- Start 40 C from a 34-36 C pilot idle; run 70 C from a 63 C maximum (`prereg:318-319`).
- 3 GiB floor from the 4.16 GiB pilot and the 2.76 GiB refusal (`prereg:317`, `:331-332`).
- 90 s warm-up as twice the pilot's 45 s heating span (`prereg:441`).
- 120 s timeout as about ten times the exploratory cold wall time (`prereg:166-167`).
- 1 s clock-edge exclusion and 2 s idle settle, from pilot lag (`prereg:355-359`, `:405-408`).
- Prefill warm-up CV of 5% (`prereg:283-287`).
- L9 gross-control observations at `num_gpu` 24/16/8 (`prereg:665`, `:712`).

### 3.2 Carries over unchanged

- Metric definitions and timing channels (`prereg:152-166`).
- Workload manifests and both hashes (`prereg:219-245`, `:257-278`); model
  name, context, seed, temperature, `num_predict`, `num_gpu`, `keep_alive`,
  stream, raw, concurrency (`prereg:188-194`).
- Aggregation and gate rule: `R_a`, `G_run`, B as the median of 30 attempt
  rates, `0.95 * B`, 2 of 3 (`prereg:468-487`).
- Residency contract and the four-step decision order, including exit codes
  (`prereg:525-548`). The `ollama ps` text format is the same CLI.
- Targets and kill thresholds for L8, L9 and L10 (`prereg:626-631`), the 5%
  allowance and the 3% session AMBER rule (`prereg:564-568`, `:591-596`).
- Session structure: 5 x 2 and 5 x 4, three calendar days, four hours apart,
  reboot mix (`prereg:572-581`).
- Evidence retention (`prereg:727-756`), record-only power draw
  (`prereg:384-390`), and the rule that guards are environment properties,
  never functions of measured speed (`prereg:310-312`).
- Sampling cadence as a design: 250 ms GPU, 1 s host (`prereg:323`).

Carries over only if confirmed: Ollama 0.35.1 (`prereg:187`) if a Linux build
exists; the model digest (`prereg:189`) if re-creating the model on Linux
reproduces it; GPU name and 6,141 MiB (`prereg:320`) once read here.

No baseline B exists, so nothing measured is invalidated by the move.

### 3.3 Pre-load VRAM

The owner's `nvidia-smi` showed 12 MiB idle with gnome-shell at 1 MiB (owner
report; not read by me). A 400 MiB floor cannot hold here. With the restored
approved contract every Linux run would stop exactly as the 2026-10-20 Windows
rehearsal did: the settle wait only accepts an in-envelope reading
(`perf_protocol.py:245-262`) and preflight then refuses
(`perf_preflight.py:316-324`). That is the correct outcome until an amendment
is approved.

The new bounds must come from a recorded Linux trace, not from this number and
not from the Windows readings in Amendment 4. Two things for the amendment to
decide, which I am not deciding here: whether a lower bound means anything
when the idle baseline is near zero (the approved text gives the lower bound
no separate rationale; see `perf-gate-amendment-4.md:16-20`), and whether a
900 MiB ceiling over a 12 MiB baseline still detects foreign allocation.

## 4. Proposed order of work

| Step | What | Who | Hardware? |
|---|---|---|---|
| 1 | Commit the Option A revert | Owner | No |
| 2 | Decide: foreground recorded as null (2.1); RAM counter (2.2); which power profile is the measured condition and whether `nvidia-powerd` stays on; Ollama install route and version | Owner | No |
| 3 | Install Ollama at the pinned version and re-create `ledger-judge-qwen3-4b-8k`; confirm version and digest | Owner (system install) | Loads no model until the owner chooses to |
| 4 | Write an exploratory, clearly unregistered Linux probe script that only records: idle `nvidia-smi` loop through a pipe, hardware and power queries, `pmon` and compute-apps output, `ollama ps` and `ollama --version` text, `/proc` and sysfs readings, idle-monitor value | Agent writes; owner reviews | No |
| 5 | Run the probe: idle with apps closed, then with the model loaded, in the chosen power profile. Label everything EXPLORATORY, as the 2026-10-16 probe was | Owner | Yes |
| 6 | Turn the recordings into a new fixture directory, leaving `owner-20261016` frozen | Agent, from owner-supplied files | No |
| 7 | Draft the Linux amendment as PROPOSED from those recordings: changed pins and bounds, carried items, fresh predictions | Agent drafts; owner edits | No |
| 8 | Approve the amendment and commit it; fix the new registration reference | Owner | No |
| 9 | Port behind the approved text: Linux host sampler emitting the existing JSON keys, conditions capture, process snapshot, deny-list file and name rule, allowlist rule, power identity and hash, `--ollama-exe` defaults, a Linux runbook; tests with fakes only | Agent; owner reviews | No |
| 10 | `gpu-smoke`, `host-smoke`, one rehearsal | Owner | Yes |
| 11 | Capture pins, build contract and manifest, then L8 | Owner | Yes |

Steps 4 to 6 come before the amendment because every changed bound needs a
recorded Linux observation to cite. Step 9 comes after approval so the port
implements registered values and cannot become the registration by default,
which is what happened with the 100 MiB floor.

## 5. UNVERIFIED

- Everything `nvidia-smi` reports on this GPU under Linux: field availability,
  units, `pstate`, clock-event bits, memory clock, power limits, `pmon`
  support, pipe flushing. Only help text was read.
- The owner-reported 12 MiB idle reading.
- Whether this machine is the registered laptop and GPU.
- Whether Ollama 0.35.1 has a Linux build, whether the model digest
  reproduces, the `ollama --version` output format, which process holds the
  GPU context, and whether the sampler can resolve the service's executable
  path.
- Which kernel driver provides `platform_profile` here, and what
  `nvidia-powerd` does to limits and draw.
- That `MemAvailable` is the right analogue of `FreePhysicalMemory`.
- Citations given from memory rather than fetched: Mutter idle-monitor
  interface documentation, kernel `sysfs-class-power`, cpufreq and amd-pstate
  documentation, NVIDIA Dynamic Boost documentation.
- Which perf tests are frozen.
- Behaviour under an X11 session; only the Wayland session was examined.
