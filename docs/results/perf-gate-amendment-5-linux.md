# Perf gate Amendment 5: Linux measurement platform

Status: **APPROVED** by the owner on 2026-11-11 (revision 2).

Drafted 2026-11-11 against `fc93202` on `perf-gate-build` and revised the same
day after the owner's loaded probe. The approval takes effect with the
owner's commit of this file together with the evidence folder; the agent does
not commit. **L8/L9/L10: NOT MEASURED.** The agent ran no measurement,
sampler, Ollama call or GPU query. The owner ran the loaded probe; the agent
read its files. The agent also read repository files, the systemd journal,
sysfs/procfs configuration, package state, the Ollama model store on disk and
`nvidia-smi` help text. Nothing here is implemented; the port starts only
after that commit (section 10).

Revision 2 (after the probe) fills the TO BE MEASURED values the probe
answers, records the owner's post-probe decisions and copies the evidence
into a tracked folder (section 2.5, Appendix A). Two of those decisions could
not be applied as worded: the reason-mask rule (4.12) and the pre-load settle
rule (4.10). The owner ruled on both, and on the other open items, on
2026-11-11 (section 11.2); the text below carries those rulings.

Citation shorthand: `prereg:N` = `docs/results/perf-gate-preregistration.md`
line N; `audit:N` = `docs/results/perf-gate-linux-port-audit-2026-11-11.md`;
`A4:N` = `docs/results/perf-gate-amendment-4.md`; `contract:N` =
`src/ledger/perf_contract.py`; `gate:N` = `src/ledger/perf_gate.py`;
`protocol:N` = `src/ledger/perf_protocol.py`; `collector:N` =
`src/ledger/perf_collector.py`. `E/` =
`docs/results/evidence/linux-probe-20261111/`, the tracked copy of the owner's
probe files. `nq:N` = `E/nvidia-q.txt`; `T1` =
`E/vram-idle-20261111T1812.csv`; `T2` = `E/vram-idle-20261111T1838.csv` (data
rows are lines 2-121 of each). `arm1/` = `E/loaded-20261111T210500/`
(`nvidia-powerd` active); `arm2/` = `E/loaded-20261111T212811/`
(`nvidia-powerd` stopped). A file named without an arm, such as
`identity.txt:35`, reads the same in both. Line numbers are file lines; in the
CSV streams the header is line 1. `journal:` and `store:` entries are reads
made on 2026-11-11 that are not files in the repository; the command is given
where they are cited.

Labels: **TO BE MEASURED** = no value exists; the rule for deriving it is
fixed here, before the data. **UNVERIFIED** = stated but not checked.
**OWNER-REPORTED** = supplied by the owner, not confirmed by the agent.

## 1. Purpose

Ledger runs on Ubuntu permanently (owner decision, 2026-11-11). The registered
protocol (approved text `5892565`, approval recorded in `852e000`, Amendments
1-3) names Windows mechanisms and carries bounds derived from Windows probes.
Amendment 4 is PROPOSED, reverted in `a05ca55` and superseded (`A4:7`); none of
its readings are reused as Linux evidence.

This amendment re-registers the measurement platform for Linux. It changes
platform pins, the host signals and the two bounds that a Windows observation
fixed (pre-load VRAM, memory clock). Since the probe it also scopes the
reason-mask rule (4.12) and tightens the pre-load settle rule (4.10), both
accepted by the owner on 2026-11-11. It changes no metric, workload, hash,
aggregation rule, target, kill threshold or exit-code precedence. All Windows
exploratory numbers become history. L8 restarts from zero on Linux.

## 2. Evidence

All of it is owner-run or configuration reading, **EXPLORATORY, NOT EVIDENCE
for L8/L9/L10**. `scratchpad/` is gitignored (`.gitignore:47`), so the probe
files were copied to the tracked folder `E/` in revision 2 (section 2.5); the
SHA-256 of every copied file is in Appendix A. Two cited files stay outside
`E/`:

```text
f7ff131741149b287dd245da690266100fe31af01e3925483964d22dfc16970f  scratchpad/fixtures-20261016-235711/api-tags.json
b03cab107087f209ac7c64e305b574474d163d6b2018e2bff3931ffff71f5bf1  probe/ollama/Modelfile.qwen3-4b-8k
```

The first is the Windows fixture (gitignored, history only); the second is
tracked.

### 2.1 The idle traces

| | T1 (before reboot) | T2 (after reboot) |
|---|---|---|
| Rows | 120 | 120 |
| First / last timestamp | 18:12:30.961 / 18:22:26.097 | 18:38:01.598 / 18:47:56.745 |
| Span; sample gaps | 595.136 s; 5.000-5.007 s | 595.147 s; 5.000-5.009 s |
| `memory.used` | 12 MiB in every row | 12 MiB in every row |
| `memory.total` | 6141 MiB | 6141 MiB |
| `pstate` | P8 in every row | P8 in every row |
| Graphics / memory clock | 210 / 405 MHz in every row | 210 / 405 MHz in every row |
| `temperature.gpu` | 35-38 C | 35-37 C |
| `power.draw` | 1.39-1.53 W | 1.41-1.54 W |

`E/vram-idle-20261111T1837.csv` holds one row (18:37:46.976), an aborted
paste. It is copied with the rest and **not used.**

What the agent confirmed from timestamps, and what stays owner-reported:

- **Reboot between the traces: confirmed.** `/proc/stat` `btime` is
  2026-11-11 18:29:55 IST; the previous boot's last journal entry is 18:29:41
  (`journalctl --list-boots`). T1 ends 18:22:26, T2 starts 18:38:01.
- **Timer stopped during both traces: confirmed.**
  `journalctl -u auto-power-profile.timer` shows Stopped 18:12:30 / Started
  18:22:31 around T1, and Stopped 18:38:01 / Started 18:48:01 around T2.
- **Charger on: consistent, not proven for the trace windows.** The owner
  script logs only when its wanted state changes
  (`/usr/local/bin/auto-power-profile`). `journalctl -t auto-power-profile`
  shows `charger=1` at 13:29:36 and no later change before the timer stop at
  18:12:30, then `charger=1 battery=80%` at 18:33:01 after the reboot and no
  later change. While the timer is stopped nothing logs, so AC during the 10
  minutes of each trace is OWNER-REPORTED.
- **No model loaded: corroborated, not recorded.** Neither trace records
  `/api/ps`. `journalctl -u ollama` for both boots contains no
  `/api/generate`, `/api/chat` or `/api/embed` request. The Ollama service was
  running during both traces (started 17:39:42, stopped 18:29:38; started
  again 18:33:01), so 12 MiB is an idle reading with the server up.
- The idle traces contain no loaded observation. Loaded-state values come
  from the probe in section 2.4. Its pre-load minute repeats the idle reading
  with AC, timer state and `/api/ps` recorded: 12 MiB in all 482 samples
  (`arm1/gpu.csv:2-242`, `arm2/gpu.csv:2-242`), `{"models":[]}`
  (`api-ps-0-preload.json:1`), `ac_online=1`, `timer=inactive`
  (`state.txt:2`, `:6`).

### 2.2 Which snapshot files reflect AC

`nvidia-q.txt`, `power-profile.txt`, `platform-profile.txt` and
`platform-profile-choices.txt` were all written at 18:08:32 (file mtimes;
`nq:4`). None of them records AC state. The journal puts 18:08:32 inside the
13:29:36-18:12:30 interval in which the timer fired every 30 s and logged no
change from `charger=1`, so **all four reflect AC, to the 30 s resolution of
the timer.** `platform-profile.txt` (`balanced-performance`) agrees: the
script writes that value only on its charger branch. The journal shows battery
periods earlier that day (11:03:48-11:06:34, 11:53:04-13:29:36); no file now
in `E/` dates from them. The loaded probe re-captured the same readings with
AC state in the same record, which removes the inference: `ac_online=1`,
`ppd=balanced`, `platform_profile=balanced-performance` at all six checkpoints
of both arms (`state.txt:2`, `:4`, `:5` and the five later blocks), and the
same choices list (`identity.txt:21`).

### 2.3 External sources fetched 2026-11-11

- Linux kernel `Documentation/filesystems/proc.rst` at tag `v7.0`, lines
  1105-1115 (`https://raw.githubusercontent.com/torvalds/linux/v7.0/Documentation/filesystems/proc.rst`;
  rendered at `https://docs.kernel.org/filesystems/proc.html#meminfo`).
- NVIDIA driver 595.99.02 README, chapter "Dynamic Boost on Linux"
  (`https://download.nvidia.com/XFree86/Linux-x86_64/595.99.02/README/dynamicboost.html`).
- Ollama API documentation at tag `v0.40.16`
  (`https://github.com/ollama/ollama/blob/v0.40.16/docs/api.md`).
- Mutter D-Bus interface `org.gnome.Mutter.IdleMonitor`
  (`https://gitlab.gnome.org/GNOME/mutter/-/raw/main/data/dbus-interfaces/org.gnome.Mutter.IdleMonitor.xml`).
- NVML header `nvml.h`, branch `main` of `NVIDIA/go-nvml`
  (`https://raw.githubusercontent.com/NVIDIA/go-nvml/main/gen/nvml/nvml.h`,
  SHA-256 as fetched `92194e389cbebc379d5e3feff30c375fab47c761030131fe1f59af963983e5fc`),
  lines 3683, 3702 and 3737: `nvmlClocksEventReasonGpuIdle` = `0x1`,
  `nvmlClocksEventReasonSwPowerCap` = `0x4`,
  `nvmlClocksEventReasonSwThermalSlowdown` = `0x20`. The branch is not tied
  to driver 595.99.02.

### 2.4 Loaded probe (owner-run 2026-11-11, EXPLORATORY, NOT EVIDENCE)

Two passes of the section 8 script. The script as run is byte-identical to the
block printed there (SHA-256 `0d4d26c6f7847ff59e525783b02501f137514e5205e7ad83a3b9494b88bde47b`
for `E/loaded-probe.sh`, both in-directory copies and the block).

| | Arm 1 | Arm 2 |
|---|---|---|
| Directory | `arm1/` | `arm2/` |
| `nvidia-powerd` | `active` at all six checkpoints (`arm1/state.txt:7`, `:19`, `:31`, `:43`, `:55`, `:67`) | `inactive` at all six (`arm2/state.txt`, same lines) |
| Window (IST) | 21:05:00 to 21:21:22 | 21:28:12 to 21:43:49 |
| Requests, all with `curl` exit 0 | 93: cold, 55 back-to-back in 300 s, 36-request block, one after 60 s idle (`arm1/requests.csv:1-93`) | 92: cold, 54, 36, one (`arm2/requests.csv:1-92`) |

How the numbers below were derived. `gpu.csv` stamps are local time (IST,
UTC+05:30) and were converted to epoch seconds before comparison with
`phases.csv` and `requests.csv`. "Decode window" is every GPU sample between
request start plus 1 s and request end minus 1 s, the registered fallback
(`prereg:405-408`). "Non-cold" is every request except `cold`. CV is the
sample standard deviation over the mean. The agent computed them from the
files with a throwaway script, not with Ledger code; the columns used are
named so they can be recomputed.

Identity on AC, the same in both arms: kernel `7.0.0-43-generic`
(`identity.txt:1`); "NVIDIA UNIX Open Kernel Module ... 595.99.02"
(`identity.txt:15`); `session=wayland` (`:17`); `amd-pstate-epp`, `powersave`,
`balance_performance` (`:18-20`); "Notebook Dynamic Boost: Supported"
(`:35`); GPU name, 595.99.02, 6141 MiB, 60.00 W default, 75.00 W maximum,
60.00 W enforced at idle, 3105 / 8001 MHz maximum clocks (`hardware.csv:2`);
Ollama 0.40.16 from the client (`ollama-version.txt:1`) and the server
(`api-version.json:1`).

| Quantity | Arm 1 (daemon active) | Arm 2 (daemon stopped) | Source |
|---|---|---|---|
| GPU stream at 250 ms | 3,921 rows; gaps 0.250-0.269 s | 3,746 rows; gaps 0.250-0.272 s | `gpu.csv` column 1; largest gap ends at line 246 / 2554 |
| Last row complete after SIGTERM | Yes | Yes | `arm1/gpu.csv:3922`, `arm2/gpu.csv:3747` |
| Host loop (bash, not the ported sampler) | 972 rows; gaps 1.008-1.023 s | 928 rows; gaps 1.008-1.050 s | `host.csv` column 1 |
| AC and platform profile | `1`, `balanced-performance` in all 972 rows | Same in all 928 rows | `host.csv` columns 2-3 |
| `MemAvailable` minimum | 10,152,964 kB (9.68 GiB) | 11,044,460 kB (10.53 GiB) | `host.csv` column 4 |
| Pre-load minute, 241 samples | P8, 405 MHz, mask `0x1`, 12 MiB, 0 %, 60.00 W limit in every sample; 35-36 C | The same; 37-38 C | `gpu.csv:2-242` |
| Enforced limit | 60.00 W at idle; first change 0.70 s after the cold request starts (line 245); 151 changes; range 60.00-75.00 W | 60.00 W in all 3,746 samples | `gpu.csv` column 6 |
| Decode windows, non-cold: samples | 1,289 | 1,306 | Lines within 464-2719 / 279-2544 |
| P-state there | P0 1,266; P3 23 | P0 1,306 | Column 2 |
| Memory clock there | 8001 MHz 1,268; 7001 MHz 21 | 8001 MHz 1,306 | Column 4 |
| Reason mask there | `0x4` 1,262; `0x24` 27 | `0x4` 1,306 | Column 11 |
| Requests with a `0x24` sample in the decode window | 14 of 92; 6 of the 36-block (`s01`, `s06`, `s12`, `s19`, `s22`, `s34`) | 0 of 91 | First: `arm1/gpu.csv:559` |
| Requests with a 7001 MHz sample in the decode window | 11 of 92 | 0 of 91 | |
| Requests with a non-P0 sample anywhere in the request | 13 of 92 | 1 of 91: the after-idle wake, first 0.51 s | `arm2/gpu.csv:2526-2528` |
| `power.draw` in decode windows (record-only) | 59.57-77.56 W, mean 73.23 | 24.91-60.29 W, mean 59.90; 36-block 59.63-60.29 | Column 5 |
| Maximum temperature | 73 C, first 248 s after the first warm request (line 1451); 71 C after 88 s (line 813) | 66 C, first after 274 s (line 1370); 66 C in every request of the 36-block | Column 7 |
| `memory.used` with the model resident | 3820 MiB in all 2,265 samples | 3820 MiB in all 2,275 samples | `arm1/gpu.csv:460-2724`, `arm2/gpu.csv:275-2549` |
| Residency as Ollama reports it | `100% GPU`, `3.9 GB`, context 8192, runner `llamacpp`; `size` = `size_vram` = 3,877,571,133 | The same | `ollama-ps-1-loaded.txt:2`; `api-ps-1-loaded.json:1` |
| `memory.used` after unload | 12 MiB at +0.21 s (line 2725); **102 MiB at +0.73 s and +0.98 s (lines 2727-2728)**; 12 MiB in every later sample (2729-3922) | 12 MiB from +0.24 s (line 2550) to the end of the file | Column 8; times from `phases.csv:7` |
| Cool-down after unload | At or under 40 C from +81 s (line 3049); 37 C after 300 s | At or under 40 C at +116 s (line 3012), 41 C once more until +118 s; 39 C after 300 s | Column 7 |
| Cold request: wall; load / prompt eval / eval | 54.31 s; 26.72 / 20.20 / 7.38 s | 7.91 s; 2.11 / 0.07 / 5.71 s | `requests.csv:1`; final record of `req/cold.ndjson` |
| Non-cold request wall time | 5.47-5.56 s | 5.56-5.62 s | `requests.csv` |
| Decode, 36-block (exploratory, never B) | Mean 63.375 tok/s; CV 0.284 % | Mean 62.322 tok/s; CV 0.138 % | Final records of `req/s01`-`s36.ndjson` |
| Decode, back-to-back 300 s | n=55; mean 63.419; CV 0.342 % | n=54; mean 62.437; CV 0.171 % | `req/w*.ndjson` |
| Decode, cold / after 60 s idle | 48.62 / 63.01 tok/s | 62.89 / 62.29 tok/s | `req/cold.ndjson`, `req/after-idle-60s.ndjson` |

Further observations the decisions rest on:

1. **Reason bit `0x20`.** By the NVML header (section 2.3) `0x24` is SW power
   cap plus SW thermal slowdown. No sample in either arm carries a bit
   outside `0x25`. With the daemon stopped the bit is still set in 82
   samples, never in a decode window and always in P3 at 7001 MHz: 8 during
   the model load at 38-42 C (`arm2/gpu.csv:245-252`), 64 in the 16 s after
   the last back-to-back request with 0 % utilisation at 50-58 C
   (`arm2/gpu.csv:2289-2352`), and 10 after unload (`arm2/gpu.csv:2553-2562`).
   The local help text says this reason means "GPU temperature is higher than
   Max Operating Temp" (`nvidia-smi --help-query-gpu`); it is set here at
   38 C. The two event counters were equal, 9,125,086,047 us, at the start of
   arm 1 (`arm1/nvidia-q.txt:105`, `:107`) with the GPU idle since boot, so
   they advance at idle; at the start of arm 2 they read 9,986,202,857 and
   9,982,700,571 us (`arm2/nvidia-q.txt:105`, `:107`). What the driver means
   by this reason on this machine is UNVERIFIED. It is not, by itself, a
   temperature excursion.
2. **Cold request, arm 1.** The GPU sat in P3 / 7001 MHz / `0x24` for 174
   samples (`arm1/gpu.csv:253-438`) while the request spent 26.72 s loading
   and 20.20 s on a 41-token prompt. It was the first model load after boot
   (`MemFree` fell 1.7 GiB across it, `arm1/state.txt:9`, `:21`, against
   0.4 GiB in arm 2). Daemon state, cold file cache and run order are
   confounded; the cause is UNVERIFIED.
3. **State changes at request edges.** After the last back-to-back request:
   arm 2 goes to P3 / 7001 MHz from +0.78 s and to P8 from +17.3 s; arm 1
   stays in P0 / 8001 MHz and reaches P8 at +18.5 s. Waking
   for the after-idle request: P0 / 8001 MHz from the first sample at +0.16 s
   (arm 1) and from +0.76 s (arm 2). On the arm 2 cold request P0 / 8001 MHz
   starts at +2.73 s, after the 2.11 s load.
4. **Idle utilisation.** `utilization.gpu` is 0 % in all 482 pre-load
   samples. In the resident idle minute it is 0 % in every sample after the
   first 2 s; one sample of 95 % / 98 % falls within 0.2 s of the request
   end.
5. **Outputs.** Every final record has `done_reason` `stop` and
   `prompt_eval_count` 41. `prompt_eval_cached_count` is 0 on the cold
   request and 40 on every repeat. `eval_count` is 359 on the cold request
   and 347 on every repeat. The repeats' texts are identical within and
   across arms; the cold texts are identical across arms; cold and repeat
   texts differ from character 431. Same prompt, seed and temperature, so the
   cached-prompt path produces a different continuation (compare
   `prereg:200`).
6. **Per-process channel.** `pmon` works on this GPU. `gnome-shell` (pid
   7992, type G) shows `-` for `sm` and `mem` and 1 MB in every row (928 /
   890 rows). `llama-server` (type C) shows 3800 MB resident and a numeric
   `sm` of 0-97 in 512 / 495 rows, and `-` in 76 / 54 rows, which fall where
   it is idle. A second, short-lived `llama-server` pid appears for one row
   at load with 10 MB (`pmon.txt:63`). Stamps have 1 s resolution; successive
   rows are 1 s (871 / 841 times) or 2 s (56 / 48 times) apart; the two
   header lines repeat (70 / 66 `#` lines). `--query-compute-apps` lists
   nothing before load, after unload and at the end, and one row with the
   model loaded: `/usr/local/lib/ollama/llama-server`, 3800 MiB
   (`compute-apps-1-loaded.csv:2`).
7. **Runner.** The server starts `/usr/local/lib/ollama/llama-server ... -c
   8192 -np 1 ... --flash-attn auto -b 1024 -ub 1024 --context-shift --keep
   4` (`arm1/ollama-journal-run.txt:14`, `arm2/ollama-journal-run.txt:582`)
   and logs "offloaded 37/37 layers to GPU" (`:169`, `:737`).
8. **Registered warm-up rule, applied offline to the back-to-back requests.**
   In both arms it first qualifies at request 17 (93.6 s / 94.9 s), with the
   GPU at 71 C / 63 C. Arm 2 then reaches 64 C at 117 s, 65 C at 185 s and
   66 C at 274 s after the first warm request (`arm2/gpu.csv:744`, `:1012`,
   `:1370`). The 36 requests after request 17 in arm 2 give mean 62.404
   tok/s, CV 0.110 %, first third 62.463, last third 62.362 (0.16 % lower).

Limits of this evidence: one pass per arm. Arm 1 ran first and contained the
first model load after boot; arm 2 started 2 C warmer. A rate difference
between the arms is therefore not a measured effect of the daemon. Ambient
temperature was not recorded.

### 2.5 Evidence folder

`E/` is a recursive copy of `scratchpad/linux-probe/` made on 2026-11-11 with
nothing excluded: 269 files, 10,356,163 bytes. It holds the two idle traces,
the aborted one-row trace, the four 18:08 snapshot files, the probe script and
both probe directories with their own `SHA256SUMS`. Checks made after copying:

- `diff -r` between source and copy reports no difference, and the sorted
  `sha256sum` listings of the two trees are byte-identical (269 entries).
- `sha256sum -c SHA256SUMS` passes inside both copied probe directories (130
  and 129 entries; each list covers every file in its directory except
  itself).
- The seven hashes recorded in revision 1 of this section for the idle traces
  and snapshot files equal the hashes of the copies (Appendix A).

The folder is untracked until the owner adds it with the approval commit. The
journal captures in it contain the machine's hostname.

## 3. What changes and what does not

| Registered item | Approved text | Amendment 5 | Section |
|---|---|---|---|
| Measured server | "native Ollama on Windows", `prereg:147-148` | Native Ollama on Ubuntu, systemd service | 4.2 |
| Who runs measurement | Owner's PowerShell, `prereg:110` | Owner's own shell (bash); agent still never launches it | 4.1 |
| Ollama version | 0.35.1, `prereg:187`; `contract:159-160` | 0.40.16 | 4.2 |
| Model digest | `208bdc6f...`, `prereg:189`; `contract:158` | `814d45e7...` (new identity) | 4.3 |
| Driver | 595.97, `prereg:320`; `contract:171` | 595.99.02, open kernel module | 4.4 |
| OS / kernel | Not registered | Ubuntu 26.04.1, kernel release pinned for the campaign | 4.1 |
| Power identity | AC + scheme GUID + settings hash, `prereg:316`; `contract:175` | AC + two profile strings + Linux settings hash; timer stopped | 4.5 |
| Dynamic Boost | "Boost behavior ... UNVERIFIED", `prereg:402-404` | Supported here; `nvidia-powerd` **stopped** for every session, refusing pin | 4.5 |
| RAM counter | "Available physical RAM", `prereg:317` | `MemAvailable`; 3 GiB floor unchanged | 4.6 |
| Owner activity | Not registered (report-only build signal, `audit:54`) | Mutter idle time; foreground null; report-only | 4.7 |
| Owner checklist and deny list | Windows apps, `prereg:327-333` | Linux names, built by an owner check | 4.8 |
| Competing-work signal | Windows GPU Engine counters, `prereg:333`, `:337-341` | `nvidia-smi pmon` per-process rows and compute-apps; a qualified guard | 4.9 |
| Foreign CUDA statement | WDDM limits, `prereg:362-371` | Linux lists compute apps; detection still UNVERIFIED | 4.9 |
| Pre-load VRAM | 400-900 MiB, `prereg:321`, `:342`; `contract:97-98` | At most 64 MiB, no lower bound, judged after 2 s of in-bound samples | 4.10 |
| Memory-clock pin | 8,201 MHz, `prereg:398-402`; `contract:99` | 8,001 MHz | 4.11 |
| Reason-mask rule | Run-wide: any bit outside idle and SW power cap invalidates, `prereg:392-398`; `gate:430-432` | Not satisfiable as worded on this driver; scoped rule, accepted by the owner | 4.12 |
| Configured power limit | N/A on Windows, `prereg:320` | Readable on Linux; enforced limit pinned at 60.00 W | 4.5 |
| `ollama ps` layout | Six columns, `collector:125` | Seven columns on 0.40.16 (adds `RUNNER`) | 6 |
| Scope draw profile | "approximately 75 W", `prereg:760-761` | About 60 W, RECORD-ONLY | 5 |
| Predictions | Made after the Windows probe, `prereg:628-631` | New rows written before any Linux load | 7 |

Unchanged (each checked for a Windows dependency; none found):

| Item | Approved text |
|---|---|
| Metric definitions, timing channels, 120 s request timeout | `prereg:152-168` |
| Workload manifests, both hashes, request options, concurrency 1 | `prereg:185-245`, `:247-278` |
| Cache policy and unload-before-run | `prereg:206-217` |
| Guards are environment or contract properties, never functions of speed | `prereg:310-312` |
| Run order, warm-up rule, diagnostics | `prereg:410-447` |
| Aggregation, B, `0.95 * B`, 2 of 3 | `prereg:466-487` |
| Residency contract and the four-step decision order | `prereg:489-562` |
| Session structure, spread and offset AMBER rules | `prereg:570-605` |
| L8/L9/L10 targets and kill thresholds | `prereg:607-652` |
| L9 control and calibration design | `prereg:654-723` |
| Evidence retention; power draw RECORD-ONLY | `prereg:384-390`, `:725-756` |
| Sampler cadence design: 250 ms GPU, 1 s host | `prereg:323` |

The decode formula is the same in the Ollama documentation at `v0.40.16`
("divide `eval_count` / `eval_duration` * 10^9"), which also documents
`prompt_eval_cached_count` and describes `prompt_eval_duration` as time spent
"evaluating uncached prompt tokens". The registered links point at `v0.35.1`
(`prereg:170-174`); for this platform the `v0.40.16` page is the reference.
The probe's raw records carry the field: 0 on the cold request and 40 of 41
prompt tokens on every repeat of the same prompt (section 2.4, item 5). Its
values for the registered unique prompts remain UNVERIFIED until those raw
records exist.

## 4. Decisions

### 4.1 Platform and kernel

- **OS: Ubuntu 26.04.1 LTS**, not 22.04 as the brief says. `/etc/os-release`
  reads `VERSION_ID="26.04"`, "26.04.1 LTS (Resolute Raccoon)" (also
  `audit:19`). See section 12, P1.
- **Kernel: pin the exact `uname -r` string, `7.0.0-43-generic`** (`audit:19`,
  re-read today), as one value for the whole campaign (first L8 session to
  last L10 session), not a value re-recorded per session. Preflight refuses on
  any other string. A kernel change after B is frozen needs a new amendment
  and a restart from L8.
- Why refuse rather than record:
  1. The kernel side of the NVIDIA driver is a per-kernel package,
     `linux-modules-nvidia-595-open-7.0.0-43-generic 7.0.0-43.43` (`dpkg -l`).
     A new kernel brings a new module build even with the userspace driver
     held.
  2. The CPU frequency driver (`amd-pstate-epp`, `audit:25`), the scheduler
     and the platform-profile driver are kernel code. Dynamic Boost works
     through cpufreq (section 4.5).
  3. The protocol requires reboots between sessions (`prereg:576`), and a
     reboot is when a new kernel takes effect. Unattended upgrades are enabled
     here (`/etc/apt/apt.conf.d/20auto-upgrades`: `Unattended-Upgrade "1"`;
     `unattended-upgrades.service` enabled) and the kernel metapackages are
     not held (`linux-image-generic-hwe-26.04`, `ii`).
  4. The session-spread test (`prereg:591-596`) cannot separate a kernel
     change from a session effect.
- Cost: kernel security updates are deferred for the campaign, which spans at
  least three calendar days per experiment (`prereg:574-575`). That is the
  owner's call (J2).
- Session type is recorded, not pinned: `XDG_SESSION_TYPE=wayland`, GNOME
  Shell 50.1 (`audit:20`). The display configuration (internal panel only, or
  an external display) is recorded by owner declaration.

### 4.2 Server

- **Native Ollama 0.40.16, systemd `ollama.service`, user `ollama`,
  `ExecStart=/usr/local/bin/ollama serve`** (`systemctl cat ollama.service`).
  The server's own log confirms the version: "Listening on 127.0.0.1:11434
  (version 0.40.16)" at 18:33:01 (`journal:` `journalctl -u ollama -b 0`).
  The probe recorded both readings: `ollama version is 0.40.16`
  (`ollama-version.txt:1`) and `{"version":"0.40.16"}` (`api-version.json:1`).
  The existing preflight compares both with the contract (`audit:109`,
  `:112`). **Any other version refuses.**
- Server configuration is part of the identity. The unit sets only `PATH`. The
  server logs its effective settings at start; at 18:33:01 they included
  `OLLAMA_NUM_PARALLEL:1`, `OLLAMA_FLASH_ATTENTION:false`,
  `OLLAMA_KV_CACHE_TYPE:` (empty), `OLLAMA_KEEP_ALIVE:5m0s`,
  `OLLAMA_MAX_LOADED_MODELS:0`, `OLLAMA_CONTEXT_LENGTH:0`,
  `OLLAMA_GPU_OVERHEAD:0`, `OLLAMA_SCHED_SPREAD:false`, `OLLAMA_VULKAN:true`.
  Several of these are the registered L9 sensitivity knobs (`prereg:667`), so
  the baseline must hold them fixed. Proposal: export and hash the logged
  settings map for the running server at capture-pins; a different hash at
  session preflight refuses. This implements `prereg:198-199` on Linux.
- The same log line names the device and backend: `library=CUDA`,
  "NVIDIA GeForce RTX 4050 Laptop GPU", `libdirs=ollama,cuda_v13`,
  `driver=13.2`; the AMD Radeon 680M integrated GPU is dropped by Ollama
  ("dropping integrated GPU"). The GPU name matches `contract:170`.
- Executable hashes are logged per `prereg:199`. The process that holds the
  GPU is not `ollama` but its child `/usr/local/lib/ollama/llama-server`
  (section 2.4, items 6-7), so the pin covers both. Read by the agent on
  2026-11-11 with `sha256sum` (not from a probe file):
  `/usr/local/bin/ollama` (44,289,232 bytes)
  `a0c1e355537b0c037f2190edd339197fe3eb00387a46d6e26be695250262a790`;
  `/usr/local/lib/ollama/llama-server` (15,096 bytes)
  `234b05b2138264f8fb263c3205e85f4c290e8afe5067e280a4f6f90cdac5696b`. The
  runner binary is small and loads its backends from
  `/usr/local/lib/ollama/` (`libggml-cpu-haswell.so`,
  `cuda_v13/libggml-cuda.so`, `arm1/ollama-journal-run.txt:21`, `:24`).
  TO BE MEASURED at capture-pins: a hash over that directory; capture-pins is
  the binding reading for all of them.
- `num_gpu=-1` (`prereg:191`) on 0.40.16 gave full offload for this model in
  both arms: "offloaded 37/37 layers to GPU", `100% GPU`, `size_vram` equal
  to `size` (section 2.4). Its behaviour when the model does not fit is not
  observed.
- The runner is started with `--flash-attn auto` although the server logs
  `OLLAMA_FLASH_ATTENTION:false` (section 2.4, item 7). Recorded, not
  interpreted; the server-settings hash and the runner command line are both
  kept.

### 4.3 Models

Full digests read from the Linux model store on disk
(`store:` `/usr/share/ollama/.ollama/models/manifests-v2/ollama.com/library/`,
each entry is a symlink to `blobs/sha256-<digest>`), compared with the Windows
fixture `scratchpad/fixtures-20261016-235711/api-tags.json`:

| Model | Linux digest | Windows fixture |
|---|---|---|
| `nomic-embed-text:latest` | `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` | identical |
| `qwen3:4b-instruct-2507-q4_K_M` | `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0` | identical |
| `qwen3:8b` | `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41` | identical |
| `ledger-judge-qwen3-4b-8k:latest` | `814d45e79cc776294ae4fafa9a7acd47cbe3e614d20b80ee83e4096fdf9e1782` | differs: `208bdc6f1ab86bcc13f626ca68b77c3619c6ca119ec7e00680cab87f39ae4f5e` |

These agree with the owner's `ollama list` short IDs. They were read from
disk; the probe's `/api/tags` reading gives the same four digests in both arms
(`api-tags.json:1`), and `/api/ps` reports `814d45e7...` for the loaded model
(`api-ps-1-loaded.json:1`). **Capture-pins re-reads all four from `/api/tags`
and that reading is the pin.** A mismatch with this table stops the port.

- All four are pinned. A changed digest for any of them refuses a session.
  The judge is what requests use; `qwen3:8b` is the L9 swap control
  (`prereg:666`, whose "exact digest ... UNVERIFIED" is now resolved for this
  store); the base 4B supplies the judge's layers. `nomic-embed-text` has no
  role in the perf path; its pin only asserts that the store did not change
  (J5).
- **The judge is a new identity.** Its manifest (`store:`, blob `814d45e7...`)
  lists the weight layer `85e4a5b7b8ef0e48af0e8658f5aaab9c2324c76c1641493f4d1e25fce54b18b9`,
  template `eade0a07...` and license `d18a5cc7...`, each identical to the base
  model's layer and marked `"from":"qwen3:4b-instruct-2507-q4_K_M"`, plus a
  new params layer `6e858dcf4a44465eac85dca7e3bbe3271a90886e1d3efb707ee7b8a90a9f9f4e`
  and the fields `"runner":"llamacpp","format":"gguf"`. Why the digest differs
  from Windows is UNVERIFIED (no Windows manifest is on disk); same weights
  and template are verified.
- **The parameter check in the brief is wrong as worded** (P2). The params
  layer is `{"num_ctx":8192,"repeat_penalty":1,"stop":["<|im_start|>","<|im_end|>"],"temperature":0.7,"top_k":20,"top_p":0.8}`:
  the base model's five parameters (`store:` blob `0914c778...`) plus
  `num_ctx`. `ollama show ledger-judge-qwen3-4b-8k --parameters` should
  therefore show `num_ctx 8192` **and** `repeat_penalty 1`, two `stop` lines,
  `temperature 0.7`, `top_k 20`, `top_p 0.8`, and nothing else. The probe
  output is exactly that list in both arms (`show-parameters.txt:1-7`).
  Registered requests override `temperature` to 0
  (`prereg:191`); the others stay as the model sets them and are held by the
  `/api/show` export hash (`prereg:196-199`; `contract:176`).
- October L1/L1b judge results were produced by `208bdc6f...` on Windows.
  They stay history and are not re-attributed to `814d45e7...`.

### 4.4 Driver

- **`driver_version` 595.99.02** (`nq:5`), "NVIDIA UNIX Open Kernel Module"
  (`/proc/driver/nvidia/version`), package `nvidia-driver-595-open
  595.99.02-0ubuntu0.26.04.1`. Preflight compares the query field with the
  contract (`audit:127-129`); any other value refuses. Additional proposed
  check: the `/proc/driver/nvidia/version` string also contains `595.99.02`,
  so a userspace/kernel-module split is caught by name.
- **The hold is incomplete** (P4). `apt-mark showhold` lists only
  `nvidia-driver-595-open` (`hi`). It pins the userspace libraries and
  `nvidia-utils-595` through `=` dependencies (`apt-cache show`), but not
  `linux-modules-nvidia-595-open-7.0.0-43-generic` or
  `linux-modules-nvidia-595-open-generic-hwe-26.04` (both `ii`), which carry
  the kernel module and follow the kernel. Owner action before L8: hold those
  two and the kernel metapackages (section 4.1), or accept that the preflight
  will refuse after an upgrade.
- Hardware fields: 6141 MiB (`T1`, `T2` every row); default 60.00 W and
  maximum 75.00 W (`nq:33`, `nq:35`), equal to the registered 60/75 W
  (`prereg:320`; `contract:173-174`); maximum clocks 3105 MHz graphics and
  8001 MHz memory (`nq:68`, `nq:70`). CUDA 13.2 (`nq:6`) is recorded only.
  The probe's query-field reading on AC agrees in both arms
  (`hardware.csv:2`), as does the kernel-module version string
  (`identity.txt:15`).

### 4.5 Power

**Registered condition (replaces `prereg:316` for this platform):**

1. `/sys/class/power_supply/ACAD/online` reads `1` throughout. Battery
   status and capacity (`BAT1`) are recorded. The two `ucsi-source-psy-USBC*`
   supplies are recorded only.
2. power-profiles-daemon active profile is `balanced`
   (`power-profile.txt`) **and** `/sys/firmware/acpi/platform_profile` is
   `balanced-performance` (`platform-profile.txt`; choices in
   `platform-profile-choices.txt`).
3. `auto-power-profile.timer` is inactive and `auto-power-profile.service` is
   not running. **Preflight refuses if the timer is active.** The unit is
   enabled and starts 20 s after boot (`systemctl cat`), so the owner stops it
   in every session, including the post-reboot ones. `nvidia-powerd.service`
   is inactive as well (rule below).
4. Both profile strings and AC are read on every 1 s host sample. **Any
   change mid-run invalidates the run: exit 2.**
5. `power_settings_sha256` on Linux is the SHA-256 of a canonical JSON record
   (sorted keys, UTF-8, no trailing newline) of: daemon profile, platform
   profile, platform-profile choices, cpufreq `scaling_driver`, the sorted
   distinct `scaling_governor` values across policies, the sorted distinct
   `energy_performance_preference` values across policies, and the
   `nvidia-powerd` state. Values today: `amd-pstate-epp`, `powersave`,
   `balance_performance` (`audit:25`, re-read). **`scaling_max_freq` is
   excluded** because Dynamic Boost writes it under load (below), which would
   make the hash a function of the workload. The hash is compared at preflight
   and at the start and end of every run.
6. `performance_mode` (`contract:179`; "recorded fan/performance mode",
   `prereg:320`) is the platform-profile string. Fan mode has no separate
   reading: UNVERIFIED whether one exists on this machine.

Why this profile pair: it is what the machine reaches on AC. The owner script
asks for `performance`, that fails, and it falls back to `balanced` plus a
direct write of `balanced-performance` (script text; journal lines
"-> performance (balanced-performance)"). The failure cause (firmware EIO on
`platform_profile=performance`) is OWNER-REPORTED; the script discards the
error text.

Caveats the per-sample check exists for:

- With the timer stopped the pair held for both probe passes, about 16
  minutes each: `balanced-performance` in all 972 and 928 host rows and
  `ppd=balanced` at all twelve checkpoints (section 2.4). Persistence over a
  multi-hour session is TO BE MEASURED by the ported host sampler in the
  first rehearsal.
- A write to `platform_profile` does not always take: at 11:03:48 the journal
  shows the script wanting `balanced` and reading back `balanced-performance`.
  Preflight must read the value, never assume it from the last command.
- Whether power-profiles-daemon 0.30 rewrites `platform_profile` on its own is
  UNVERIFIED.

**`nvidia-powerd`: stopped for every session.** Owner decision of 2026-11-11
after the probe. It replaces revision 1 of this section, which proposed
keeping the daemon active; the probe shows that proposal cannot produce a
valid run, and I agree with the change. The unit is enabled and was active
again when read at about 21:55 on 2026-11-11 (`systemctl is-enabled`,
`is-active`), so it must be stopped for each session.

- What it is: the daemon "provides support for the NVIDIA Dynamic Boost
  feature"; Dynamic Boost "manages GPU and CPU power, according to the
  workload", "by shifting power between the GPU and the CPU", is active on AC
  "provided there is enough load on the GPU", and "requests the CPUFreq
  Governor to set the CPU frequency by updating the ...
  `scaling_max_freq` sysfs entries" (README 595.99.02, section 2.3).
- This firmware supports it: "Notebook Dynamic Boost: Supported"
  (`identity.txt:35`), and the daemon is not inert (next bullet).
- Evidence with the daemon active (arm 1, section 2.4): the enforced limit
  changed 151 times between 60.00 and 75.00 W; 14 of 92 non-cold requests,
  6 of them in the 36-request block, had a `0x24` sample inside the decode
  window, and 11 had a 7001 MHz sample there; the GPU passed 70 C 88 s into
  the warm requests and reached 73 C. Under the registered clock, reason and
  temperature rules (`prereg:319`, `:392-400`) a 36-request scored block run
  that way would not be valid.
- Evidence with the daemon stopped (arm 2): the enforced limit is 60.00 W in
  all 3,746 samples; all 1,306 decode-window samples are P0, 8001 MHz, mask
  `0x4`; the maximum is 66 C.
- Cost, exploratory only: the 36-block mean is 62.32 against 63.38 tok/s
  (1.7 % lower) and the draw is about 60 W instead of about 73 W. The gate
  therefore measures the 60 W-capped configuration, not the Dynamic Boost
  one the machine runs day to day. That is a scope statement the owner
  accepts with this decision (section 5, scope row).
- What the decision does not rest on: the rate difference between the arms.
  One pass per arm, with run order and starting temperature confounded
  (section 2.4), cannot attribute it.
- Rule:
  1. Preflight refuses unless `systemctl is-active nvidia-powerd.service`
     prints `inactive`.
  2. The state is read on every 1 s host sample and at the start and end of
     every run; any other state is exit 2. The long-lived sampler must not
     start a process per sample (section 9, item 1), so it cannot call
     `systemctl` each second. The source it reads is TO BE MEASURED at
     `host-smoke`. Candidate: the control-group directory
     `/sys/fs/cgroup/system.slice/nvidia-powerd.service`, which existed with
     the unit active (read at about 21:55 on 2026-11-11); its absence with
     the unit stopped has not been observed.
  3. **Enforced limit pin:** `enforced.power.limit` equals
     `power.default_limit`, 60.00 W (`hardware.csv:2`), at preflight, and
     the same equality holds in every 250 ms GPU sample; any other value is
     exit 2 (per-sample check accepted by the owner, O5). With the daemon
     stopped the limit is a configuration property (3,746 of 3,746 samples),
     not a function of the workload, so `prereg:310-312` permits it as a
     guard, and it detects the daemon's effect directly: in arm 1 the limit
     left 60.00 W 0.70 s after the first request began (`arm1/gpu.csv:245`).
     `power.draw` stays **RECORD-ONLY** (`prereg:384-390`).
  4. Session procedure: `sudo systemctl stop auto-power-profile.timer
     nvidia-powerd.service` before the session and `sudo systemctl start`
     for both afterwards. Both units are enabled, so both come back after a
     reboot and the post-reboot sessions (`prereg:576`) need the same step.
- Recorded only: `nvidia-smi -q` shows "Requested Power Limit" as `N/A` with
  the daemon active and `60.00 W` with it stopped (`arm1/nvidia-q.txt:199`,
  `arm2/nvidia-q.txt:199`).
- Arm 1 is retained in `E/` as the evidence for this decision. Neither arm's
  decode rates become B.

### 4.6 RAM guard

**`MemAvailable` from `/proc/meminfo`, at least 3 GiB throughout**
(`prereg:317`; `contract:94`). `MemFree`, `SwapTotal` and `SwapFree` are
recorded alongside and decide nothing.

Kernel definition (section 2.3): "MemAvailable: An estimate of how much memory
is available for starting new applications, without swapping. Calculated from
MemFree, SReclaimable, the size of the file LRU lists, and the low watermarks
in each zone. The estimate takes into account that the system needs some page
cache to function well, and that not all reclaimable slab will be reclaimable,
due to items being in use." `MemFree` is "Total free RAM". The registered
wording is "Available physical RAM", and the guard's purpose is to refuse a
machine under memory pressure, which reclaimable page cache is not. On this
machine the two counters differed by more than 4 GiB (7.96 against 3.82 GiB,
`audit:29`, `:199`), so `MemFree` would refuse sessions for holding a file
cache. The 3 GiB number carries; its adequacy was UNVERIFIED on Windows and is
UNVERIFIED here. That `MemAvailable` is the analogue of the Windows counter
the build used is a judgement (`audit:165`), not a measured equivalence.

### 4.7 Owner activity

- Idle input: D-Bus `org.gnome.Mutter.IdleMonitor.GetIdletime` on
  `/org/gnome/Mutter/IdleMonitor/Core`, one unsigned 64-bit value in
  milliseconds (interface XML, section 2.3; a live call worked under Wayland,
  `audit:158`). If the call fails the field is null.
- `foreground_process` is **null** on Wayland, `foreground_non_ascii` false.
  GNOME refused both routes here (`audit:159`, `:177-195`).
- **Both stay report-only** and enter no decision, as today (`audit:54`).
  Consequence: owner activity is evidenced by idle time alone.

### 4.8 Deny list and process identity

- The registered checklist (`prereg:327-333`) keeps its intent with Linux
  content: save work, close optional GPU-using and browser/Electron apps,
  confirm the RAM floor afterwards. Owner declaration adds: no external
  display attached (UNVERIFIED whether the external ports are wired to the
  NVIDIA GPU on this machine).
- Matching: a deny entry matches a process when it equals the basename of
  `/proc/<pid>/exe`, or, where `exe` is unreadable, equals `/proc/<pid>/comm`.
  `comm` is truncated to 15 characters and `exe` of another user's process
  needs ptrace-read permission (`audit:207-214`), so each entry records both
  forms as observed. Comparison is case-sensitive (`audit:217-218`). The
  `.exe` shape rule goes (`audit:82-83`).
- Never deniable: any name beginning `ollama` (existing rule, `audit:84-85`),
  the name `llama-server`, and any name matching the measuring process or one
  of its ancestors (interpreter, shell, terminal). `llama-server` is added
  because the probe shows it is the process that holds the GPU
  (`compute-apps-1-loaded.csv:2`), and the existing prefix rule does not
  cover it. The ancestor rule is new: on Linux a generic name such as the
  Python interpreter could otherwise refuse the runner itself.
- **The list is not written here.** The owner builds it from a closed-app
  check on this machine (`audit:219-220`); it must be `OWNER_REVIEWED` before
  a real session; `PROPOSED` stays acceptable only for dry runs and rehearsals
  (`audit:88-89`). The 11 Windows entries (`audit:79-81`) are not translated.
- Ollama's GPU processes are identified by control group, not path: a process
  is Ollama when `/proc/<pid>/cgroup` names `ollama.service`. The path method
  (`audit:115`) fails because the service runs as another user
  (`audit:210-214`). The GPU context is held by
  `/usr/local/lib/ollama/llama-server`, a child the server starts per load
  (section 2.4, items 6-7), listed by `pmon` as `llama-server`, type C. The
  server's main process is readable this way: `/proc/<MainPID>/cgroup` reads
  `0::/system.slice/ollama.service` (agent read, 2026-11-11, model not
  loaded). The same read for a live `llama-server` child is TO BE MEASURED at
  the port's first owner-run smoke; so is the one-row pid seen at load
  (`pmon.txt:63`), which may exit before its control group can be read. A
  `llama-server` outside `ollama.service` is a foreign compute process.

### 4.9 Competing-work signals

The registered guard cannot run: the Windows GPU Engine counter set does not
exist (`audit:233`). The probe shows that `nvidia-smi pmon` gives per-process
rows on this GPU (section 2.4, item 6), and the owner decided after the probe
to define the guard on that basis.

Channel: one long-lived `nvidia-smi pmon -d 1 -s um -o DT`. Its parser skips
every line beginning `#` (the header repeats, 70 times in
`arm1/pmon.txt`) and treats `-` as "no value reported". Stamps have 1 s
resolution and successive rows were 1 s or 2 s apart, so "two successive
samples" means two successive `pmon` rows for the same pid.

| Registered signal | Linux rule | State after the probe |
|---|---|---|
| Unexpected process identity is exit 2, `prereg:337-339` | Every `pmon` row belongs to Ollama (control group `ollama.service`, 4.8) or to the allowlist frozen at capture-pins. Any other row is exit 2, never an automatic allowlist update | Observed set, both arms, 32 minutes: `gnome-shell` (pid 7992, type G, 1 MB) and `llama-server` (type C). The frozen allowlist is expected to be `gnome-shell` alone; capture-pins binds it |
| Non-Ollama engine utilisation over 5% in two successive 1 s samples, also for allowlisted processes, `prereg:337-341` | For every non-Ollama row: a numeric `sm` over 5 in two successive rows is exit 2. `-` is not counted as busy and is not evidence of zero | `gnome-shell` reported `-` in all 1,818 rows. **No non-Ollama process ever reported a number, so whether `pmon` shows utilisation for a foreign process on this GPU is UNVERIFIED** |
| No-request whole-GPU utilisation over 5% twice, after 2 s settle, in a 10 s idle check, `prereg:355-360` | `utilization.gpu` in the existing sampler (`audit:120-122`); rule unchanged | Feasible: 0 % in all 482 pre-load samples, and 0 % after the first 2 s of the resident idle minute (section 2.4, item 4) |
| Foreign CUDA, `prereg:362-371` | A type C `pmon` row outside `ollama.service` is exit 2 by the identity rule. `--query-compute-apps` is read at preflight (must list nothing with the model absent), after load and at the end (must list only `/usr/local/lib/ollama/llama-server`) | Compute-apps listing works and matched those expectations in both arms. Detection of a real foreign CUDA workload stays **UNVERIFIED** until the rehearsal demonstration the owner ruled in (below). `cuda_guard_reference` stays unbound (`contract:181-183`) |
| Required signals readable, `prereg:362-363` | No `pmon` row for longer than the host gap limit (3 s) is exit 2 | The longest spacing between `pmon` stamps was 2 s in both arms |

**This is a qualified, incomplete load guard.** It sees listed processes and
their identity; it has not been shown to see a foreign workload's
utilisation, and foreign CUDA detection is not demonstrated. `prereg:367-369`
requires either that demonstration or "an explicit owner-approved new
registration accepting a qualified, incomplete load guard". The owner
accepted the qualified guard on 2026-11-11 (O6) with this condition, in the
owner's words:

> Rehearsal must include a deliberate foreign GPU workload, run while a
> measured request is in progress, to show pmon detection; until shown, the
> guard stays qualified and its limit is published.

What follows from that ruling:

- It is the authorisation that `prereg:370-371` withheld, limited to an
  owner-run rehearsal. The agent does not launch it.
- The rehearsal run that contains the foreign workload is expected to end
  exit 2 and is never evidence for L8/L9/L10.
- Until the demonstration exists, every report that relies on this guard
  states the limit above: listed processes and their identity are seen; a
  foreign workload's utilisation and foreign CUDA detection are UNVERIFIED.
- Agent's reading of "shown", for the owner to correct: the foreign process
  appears as a `pmon` row while the request is in flight and the run ends
  exit 2 by the identity rule or the utilisation rule. The report says which
  rule fired and whether `sm` was numeric for that process. The owner chooses
  the workload; it is not specified here.

### 4.10 Pre-load VRAM guard

**Decided by the owner on 2026-11-11 after the probe: `memory.used` at most
64 MiB in every sample of the pre-load window, with the model verified
absent. No lower bound.** This replaces the 400-900 MiB envelope
(`prereg:321`, `:342-348`). Model absence through `/api/ps` (and `ollama ps`,
`audit:113`) stays a separate mandatory check, and the 10 s idle check
(`prereg:355-360`) applies with the new bound. The owner's instruction was to
read the value "after the existing settle rule". The existing settle rule
does not cover what the probe shows, so the owner accepted the stricter rule
under "Settle rule" below (O2).

Upper bound, reasoning:

- Observed: 12 MiB in all 240 rows across one reboot (`T1`, `T2`), and 12 MiB
  in all 482 samples of the two pre-load minutes of the probe
  (`arm1/gpu.csv:2-242`, `arm2/gpu.csv:2-242`), zero spread. A band fitted to
  that would be a statement about one evening, so the bound is set from what
  it must catch, not from the spread.
- What it must catch is a foreign client on this GPU. Here the desktop does
  not live on it: an idle session leaves 12 MiB, against 156-275 MiB for the
  Windows desktop with apps closed and about 630 MiB with apps open
  (`A4:62-67`, `prereg:321`; history only). So on Linux almost any allocation
  above the floor is foreign, and the guard works as a tripwire, not as a
  capacity check.
- 64 MiB is the observed value plus 52 MiB, a little over five times the
  reading. It admits at most 52 MiB of allocation that the traces did not
  show.
- Reference sizes: the smallest model in the store has 261.6 MiB of weights
  (`nomic-embed-text`, 274,302,450 bytes) and the judge 2,381.6 MiB
  (2,497,293,446 bytes; both from the fixture `api-tags.json`, the same sizes
  in the probe's `api-tags.json:1`). The resident judge held `memory.used` at
  3820 MiB in every sample of both arms (section 2.4), about 60 times the
  bound and 1.6 times its weight file. The smallest Windows closed-desktop
  reading, 156 MiB (`A4:51`), would be refused.
- Keeping 900 MiB over a 12 MiB floor would admit 888 MiB of foreign
  allocation, more than three times the smallest model's weights. That is the
  insensitivity `audit:293-295` asks about, and `A4:89-91` already conceded
  it for a 156 MiB floor.
- A false refusal here is cheap: it happens before load, costs no measured
  data and tells the owner to look. A miss can contaminate a run. That
  asymmetry is why the margin is not larger.
- Limits, stated plainly: a client holding under 52 MiB passes. gnome-shell
  sits at 1 MiB (OWNER-REPORTED), so small clients exist; the identity signal
  in 4.9 is what covers them, if it proves observable. Sensitivity and
  false-alarm rate are UNVERIFIED, as they were for the Windows envelope
  (`prereg:321`).
- **Post-unload evidence** (the state the guard is mostly evaluated in,
  `prereg:412-415`). In both arms `memory.used` was back at 12 MiB in the
  first sample after `ollama stop`, 0.21 s and 0.24 s after the unload mark
  (`arm1/gpu.csv:2725`, `arm2/gpu.csv:2550`). In arm 2 it stayed at 12 MiB
  for the remaining 300 s. In arm 1 it read **102 MiB in two samples, 0.73 s
  and 0.98 s after the mark (`arm1/gpu.csv:2727-2728`)**, then 12 MiB in every
  later sample (lines 2729-3922). `/api/ps` already listed no model
  (`arm1/api-ps-4-unloaded.json:1`), `--query-compute-apps` listed nothing
  (`arm1/compute-apps-4-unloaded.csv`), and `pmon` has no row for that second.
  The same 102 MiB value appears at the start of every load
  (`arm1/gpu.csv:246`, `:248-252`; `arm2/gpu.csv:246`, `:248`). Its cause
  after an unload is UNVERIFIED.
- Redraft trigger from revision 1: "any model-absent settled reading in the
  probe exceeds 64 MiB, or the post-unload plateau differs from the pre-load
  plateau". The plateau is the same in both arms, 12 MiB. Whether the two
  102 MiB samples count as "settled" depends on the settle rule, which is why
  that rule is redrafted here instead of the bound.

Settle rule (accepted by the owner on 2026-11-11, O2):

- The build's rule is: after absence is verified, wait for the first fresh
  GPU sample inside the envelope, then start monitoring; every later sample
  before load must be inside it (`protocol:246-262`, `:375-378`;
  `gate:434-437`). The 2 s allowance in the registered idle check applies to
  utilisation only (`prereg:355-357`; `gate:474`).
- Applied to arm 1 with a 64 MiB bound, that rule settles on the 12 MiB
  sample at +0.21 s and then meets 102 MiB twice inside the monitored window:
  `preload_vram_invalid`, exit 2. One of the two observed unloads would have
  refused.
- **Rule:** the pre-load window starts only after every GPU sample in a
  continuous 2 s span following verified absence is at or under 64 MiB. The
  30 s limit on the wait is unchanged (`protocol:76`); samples before that
  point are recorded and labelled, not judged. 2 s is the allowance the
  registration already uses for GPU reading lag. The transient ended 0.98 s
  after the unload mark, so this leaves about 1 s on one observation.
- Alternative considered and not taken: keep the existing rule and accept
  that some run starts refuse. A refusal there costs no measured data; its
  rate is UNVERIFIED (two unloads observed).
- Also not taken: raising the bound to 128 MiB so that the transient passes.
  That would fit the bound to one reading and admit 116 MiB of unseen
  allocation for the whole window.
- TO BE MEASURED in the first owner rehearsal on the ported code: how often
  the post-unload transient occurs and how long it lasts, over at least ten
  unloads.

Lower bound: **none** (contract value 0). `A4:27-31` already says the old
floor was a baseline-consistency reading and that "a low reading alone cannot
establish foreign allocation". With a floor at 12 MiB there is no meaningful
"unexpectedly low" state left to refuse: any bound from 1 to 12 MiB would fit
the flat trace exactly, which the owner ruled out, and would refuse a cleaner
machine. An unreadable or non-numeric `memory.used` still refuses through the
required-signal rule (`prereg:362-363`), which is the only failure a lower
bound could have stood in for.

The loaded whole-GPU suspicion interval and expected residency are untouched:
both are frozen from valid Linux L8 runs (`prereg:499-509`). The Windows
4,414 MiB / 3.9 GB observation (`prereg:495`) is history.

### 4.11 Memory-clock pin

`memory_clock_mhz` is registered as 8,201 from 633 Windows P0 samples
(`prereg:398-402`; `contract:99`). On Linux the idle value is 405 MHz (`T1`,
`T2`, `nq:57`) and the reported maximum 8001 MHz (`nq:70`).

**Pin: 8,001 MHz** (owner decision of 2026-11-11, by the binding rule below).
With the daemon stopped, all 1,306 decode-window samples of the 91 non-cold
requests show 8001 MHz and nothing else (`arm2/gpu.csv`, column 4, within
lines 279-2544). The value equals the reported maximum (`hardware.csv:2`); it
is pinned because it was observed, as `prereg:401` requires, not because it
is the maximum. The pin holds only together with section 4.5: with the daemon
active the same windows show two values, 8001 MHz (1,268 samples) and
7001 MHz (21 samples), and the rule's second branch would have sent this
section back. The guard's scope is unchanged: decode windows of warm-up and
scored requests (`gate:440-452`, `:564`), 1 s edges excluded.

Binding rule, fixed in revision 1 before the data:

- Take every GPU sample inside a request interval, excluding the first and
  last 1 s of each request (the registered exclusion, `prereg:405-408`).
- If those samples show exactly one `clocks.current.memory` value, that value
  is the pin, and the registered rule carries: any active-generation sample
  with a different value is invalid.
- If they show more than one value, the exact-equality guard is not usable as
  registered. The pin is not set to the most common value; this section is
  redrafted and reviewed before approval.
- The value is not taken from `clocks.max.memory`, for the reason given at
  `prereg:401`.

### 4.12 Reason-mask rule (ruled by the owner, O1)

The owner's post-probe instruction kept this rule unchanged: only the
registered SW power cap is allowed, and thermal slowdown invalidates. **As
registered and as built, that rule cannot be met on this driver even with the
daemon stopped.** The owner therefore accepted the scoped rule below on
2026-11-11; it is the smallest scoping that can be met.

- Registered text: idle `0x1` is allowed with no request in flight; zero mask
  and SW power cap `0x4` during generation are expected; "Hardware/software
  thermal slowdown, hardware power-brake, or any active reason not identified
  as idle or the registered SW power cap invalidates the run"
  (`prereg:392-397`). The build applies it to every GPU sample of the run:
  any bit outside `0x5` is `unexpected_throttle_bits` (`gate:418`,
  `:430-432`).
- Observed with the daemon stopped (section 2.4, item 1): mask `0x24`, which
  includes the SW thermal slowdown bit `0x20`, in 82 samples of arm 2. None
  is in a decode window. They sit in the model load (8 samples at 38-42 C),
  in the 16 s after generation stops (64 samples) and after unload (10
  samples). Every registered run contains a cold load and a 60 s idle after
  scoring (`prereg:412-415`, `:431-433`), so every run would carry the bit
  and be invalid.
- **Rule for this platform:**
  1. Any bit outside `0x25` in any sample of the run invalidates it. This
     keeps hardware slowdown, hardware thermal slowdown, power brake and every
     other reason exactly as registered.
  2. Bit `0x20` in any decode-window sample of a warm-up or scored request
     invalidates the run. The window is the one the memory-clock guard
     already uses (`gate:440-452`, `:564`). This is the registered rule where
     it bears on the measurement; arm 1 fails it in 14 of 92 requests, arm 2
     in none of 91.
  3. Bit `0x20` in any other sample (load and prompt phase of the cold
     request, the 1 s request edges, no request in flight, diagnostics after
     scoring) does not invalidate. Each run reports the count of such
     samples, their phase and their temperature range.
  4. The 70 C limit at every sampled point (`prereg:319`; `gate:427-428`) is
     unchanged and remains the run-wide thermal guard.
- Why this is not a relaxation to admit a result: the bit is set at 38 C with
  the GPU idle in P3, which is not the condition the registered sentence was
  written to exclude; the samples it would now tolerate are outside every
  interval that enters a score; and it is written before any L8 data exists.
- What stays UNVERIFIED: what the driver means by this reason here; whether
  the named fields (`clocks_event_reasons.sw_thermal_slowdown` and the
  others, listed in the local `nvidia-smi --help-query-gpu`) agree with the
  mask. The port adds those named fields to the sampler so that the
  driver-specific mapping is recorded with the raw mask, as `prereg:397`
  requires; agreement is TO BE MEASURED at `gpu-smoke`.
- Alternatives considered and not taken: (a) keep the run-wide rule, which
  yields no valid run and therefore means not proceeding; (b) tolerate `0x20`
  outside decode windows only while the P-state is not P0, which matches
  arm 2 (all 82 samples are P3) but fits the rule to one pass.

## 5. Other registered values that came from Windows probes

"Carries" = the number stays and the reason is given. "Platform-independent"
= a design or utility choice with no hardware origin. Rows that revision 1
marked "re-derive" now state what the probe showed (section 2.4; arm 2 is the
registered configuration). A re-derived value that contradicts the carried
number is a redraft before approval, never a silent change; rows marked O
were ruled on by the owner on 2026-11-11 (section 11.2).

| Value | Approved text | Windows origin | Disposition |
|---|---|---|---|
| Decode references 59.77 tok/s (CV 0.22%, n=5) and 63.19 tok/s (CV 0.27%, n=13); +5.7% shift | `prereg:116-118`, `:138-143`, `:817-820` | Owner probes | History only. Never thresholds; B is "never the pilot's 59.77" (`prereg:483`). The open +5.7% question is a Windows question and closes with the platform |
| 39.8 against 58.8 tok/s dip | `prereg:121`, `:764-765` | Owner finding | History only |
| Request timeout 120 s | `prereg:166-167`; `contract:119` | About ten times the exploratory cold wall time | Carries, **O3**. Cold wall time was 7.91 s in arm 2 and 54.31 s in arm 1, the first load after boot (26.72 s load, 20.20 s prompt evaluation). 120 s is 2.2 times the slower one, not ten times. Revision 1 said "redraft if it is not well under 120 s" without a number; the owner ruled that 120 s stays. Cold wall time of a post-reboot load with the daemon stopped: TO BE MEASURED in the first post-reboot rehearsal, before L8; over 60 s brings the question back to the owner |
| RAM floor 3 GiB | `prereg:317`, `:331-332`; `contract:94` | 4.16 GiB pilot, 1.6 GB incident, 2.76 GiB refusal | Carries; counter per 4.6 |
| Start temperature at most 40 C | `prereg:318`; `contract:95` | Pilot idle 34-36 C | Carries. Linux idle is 35-38 C (`T1`, `T2`, both pre-load minutes). After unload the GPU was at or under 40 C from 81 s (arm 1) and 118 s (arm 2), and read 37 C and 39 C after 300 s. The margin after five minutes is 1 C in arm 2, so waits between runs are expected. Cool-down time between runs of one session: TO BE MEASURED in rehearsal |
| Run temperature at most 70 C | `prereg:319`; `contract:96` | 63 C maximum over 90 s | Carries, no raise (owner decision). Arm 2: 66 C maximum over 503 s of continuous load, and 66 C in every request of the 36-block, so a plateau with 4 C of margin. One pass; ambient temperature not recorded. Arm 1 reached 73 C, another reason the daemon is stopped |
| GPU name, 6,141 MiB, 60/75 W | `prereg:320`; `contract:170-174` | Windows query | Carries; confirmed on Linux on AC (`hardware.csv:2`; 4.2, 4.4) |
| Sampler periods 250 ms / 1 s | `prereg:323`; `contract:100-101` | Design | Platform-independent |
| GPU gaps at most 2 s; over-1 s intervals at most 1% of time; host gaps at most 3 s | `prereg:324`; `contract:102-105` | Observed 1.69 s maximum, two late intervals in 1,553 samples | Carries. The probe's 250 ms stream under load had a largest gap of 0.269 s / 0.272 s and no interval over 1 s in 7,667 samples. The probe's host loop (largest gap 1.050 s) is a bash loop, not the sampler. GPU gaps with the collector running and host gaps of the ported sampler: TO BE MEASURED at `gpu-smoke` and `host-smoke` |
| Busy threshold 5%, two samples | `prereg:337-341`; `contract:106-107` | Idle maximum 1.4% | Carries. Linux idle: `utilization.gpu` 0 % in all 482 pre-load samples; the only non-Ollama process reports no per-process value. Signal source per 4.9 |
| Idle check 10 s, first 2 s ignored | `prereg:355-360`; `contract:108-109` | Sub-second ramp in the pilot | Carries. Pre-load: 0 % throughout. After a request ends, one sample of 95 % / 98 % within 0.2 s and 0 % from then on, so 2 s covers the lag seen |
| Throttle bits: idle `0x1` allowed without a request, also in P0; software power cap `0x4` expected during generation; any other active reason invalid | `prereg:392-398` | 236 P0 idle samples | **Redrafted in 4.12 and accepted by the owner, O1.** In decode windows with the daemon stopped the only mask is `0x4` (1,306 samples), so the allow-set carries there. Outside them `0x24` occurs in every load and after every generation, which the run-wide rule cannot admit |
| Memory clock 8,201 MHz | `prereg:398-402`; `contract:99` | 633 P0 samples | **8,001 MHz** (4.11) |
| Clock-edge exclusion 1 s | `prereg:405-408`; `contract:110` | Sub-second wake lag | Carries. Waking from P8, P0 / 8001 MHz was reached by +0.16 s (arm 1) and +0.76 s (arm 2), one observation each; back-to-back requests in arm 2 show no transition at their edges |
| Warm-up at least 90 s and six requests; windows of three; CV and mean drift at most 1%; temperature drift at most 2 C; at most 30 requests or 300 s | `prereg:416-425`, `:441-445`; `contract:111-118` | 90 s is twice the pilot's 45 s heating span | Numbers carry; **the stated reason does not, O4.** In arm 2 the GPU went from 47 C to 64 C in 117 s, 65 C in 185 s and its 66 C plateau in 274 s, so 90 s is about a third of the heating span, not twice it. The registered rule still qualifies at request 17 (95 s, 63 C), and the 36 requests after it drift 0.16 % from first to last third with CV 0.110 % (section 2.4, item 8). The plateau is inside the 300 s ceiling, so `prereg:443-445` is not triggered. Owner ruling: the numbers stay. Reason as restated for this platform: 90 s is a minimum before the empirical window test may pass, not a multiple of the heating span |
| Scored interval over 45 s | `prereg:427-430`; `contract:120` | Pilot heating span | Carries; depends on output length and speed, not on the OS |
| 60 s post-score idle, then diagnostics | `prereg:431-433` | Design | Platform-independent |
| Prefill arm: 1,917-token observation; warm-up CV at most 5% from 0.592/0.592/0.593 s | `prereg:255`, `:283-287` | Exploratory script | Report-only; carries. UNVERIFIED on Linux; no gate consequence. The probe's 41-token prompt (40 cached on repeats) says nothing about the 1,917-token arm |
| Residency prior 100% GPU, about 4,414 MiB, 3.9 GB | `prereg:495` | Owner probe | History only; frozen from Linux L8 instead. Linux exploratory reading: `100% GPU`, `3.9 GB`, 3820 MiB whole-GPU in both arms; it is not the frozen value |
| L9 gross controls `num_gpu` 24/16/8: residency 100/63/45/28%, decode about 63 / 16-19 / 10-11 / 8-10 tok/s, 3,250/2,485/1,775 MiB | `prereg:665`, `:712` | Two requests per dose | History only. Eligibility "by residency" must be re-established on Linux and 0.40.16 in an owner-approved exploratory step before L9. Not needed before L8 |
| 8B "about 5.2 GB" | `prereg:666` | Owner report | Digest now pinned (4.3); residency TO BE MEASURED before the L9 arm |
| 5% allowance; 1% and 3% CV; 3% spread and offset; 10% and 15% L9; L10 bands | `prereg:564-568`, `:591-596`, `:633-652` | 1% is "about 4.5 times" the pilot CV | Carry unchanged. These are targets and kills; `prereg:611-613` forbids tuning them |
| Scope: "approximately 75 W draw profile" | `prereg:760-761` | Owner finding | Replace with "approximately 60 W, enforced limit 60.00 W, `nvidia-powerd` stopped": arm 2 drew 59.63-60.29 W in the 36-block. RECORD-ONLY; the L8 traces supply the registered description |
| Counters `SW Power Capping` and `SW Thermal Slowdown`, both 4,605,806,921 us at idle | `nq:22`, `nq:24` | Linux, new | Not registered. Equal again at the start of arm 1 (9,125,086,047 us, `arm1/nvidia-q.txt:105`, `:107`) and 3.5 s apart at the start of arm 2 (`arm2/nvidia-q.txt:105`, `:107`). They advance while the GPU is idle; meaning UNVERIFIED. Recorded only, never a guard |

## 6. Campaign

- Windows exploratory numbers, the Windows rehearsal and the Windows fixtures
  under `tests/fixtures/perf/owner-20261016/` are history. No B exists, so
  nothing measured is invalidated (`audit:278`).
- **L8 starts from zero on Linux** under the unchanged L8/L9/L10 rules. I
  looked for a decision rule that depends on Windows and found none: the
  rules at `prereg:466-562` and `:607-652` use only Ollama response fields,
  `ollama ps` text and session bookkeeping.
- One dependency, now resolved as a build change and not a rule change: the
  residency comparison parses `ollama ps` text (`audit:113-114`) and accepts
  exactly six columns, `NAME ID SIZE PROCESSOR CONTEXT UNTIL`
  (`collector:125-126`). On 0.40.16 the header has seven:
  `NAME ID SIZE PROCESSOR CONTEXT RUNNER UNTIL`
  (`ollama-ps-1-loaded.txt:1`, row at `:2`). The current parser would return
  `ps_text_unreadable` for every reading. The port parses seven columns and
  treats `RUNNER` (`llamacpp` here) as part of the pinned residency text.
- Sessions: 5 x 2 and 5 x 4, three calendar days, four hours apart, at least
  two sessions after a reboot and two not (`prereg:572-581`). On Linux a
  post-reboot session additionally needs the timer and `nvidia-powerd`
  stopped (4.5) and the kernel unchanged (4.1).
- The contract's `registration_commit` (`contract:150`) becomes the approval
  commit of this amendment, so every Linux contract identity differs from
  every Windows one.

## 7. Predictions, written before any Linux load

Targets and kill rules are the registered ones (`prereg:626-631`). These rows
replace only the prediction column for this platform. They are written with
zero Linux decode observations. The owner may add one revised prediction
after the loaded probe and before approval; both versions stay in the file.

| Row | Prediction on Linux |
|---|---|
| L8 noise | Within-session CV at or under 1% is plausible only by analogy with the Windows 0.22% and 0.27% (history). Pooled CV and session spread are UNVERIFIED. A load-following power controller and an untested profile persistence make AMBER a material risk |
| L9 gross detection | UNVERIFIED on 0.40.16. INCOMPLETE until the `num_gpu` controls are re-established here |
| L9 sensitivity | INCOMPLETE; no candidate is bound (unchanged from `prereg:630`) |
| L10 false blocks | UNVERIFIED. 0-1 of 20 is not predicted |

The rows above were written before the probe and stay as written. The one
permitted revision, made by the owner on 2026-11-11 after reading the probe
(section 2.4) and before any L8 run (O8):

| Row | Owner prediction after the probe |
|---|---|
| L8 noise | "Within-session CV at or under 1% is expected with nvidia-powerd stopped. Session spread above 3% (AMBER) remains the main risk, especially for post-reboot sessions." |

The L9 and L10 rows are not revised. What the owner had seen when writing
it: one exploratory session per arm, with a 36-block CV of 0.138 % in the
registered configuration; no between-session or post-reboot observation.

## 8. Loaded-probe specification (owner-run, EXPLORATORY, NOT EVIDENCE)

**Run by the owner on 2026-11-11, twice** (section 2.4). The text below is the
specification as written in revision 1, kept unchanged because it is what was
executed. Each pass took about 16 minutes. Both output streams ended with a
complete row after SIGTERM.

Purpose: supply every TO BE MEASURED value above from one run. It uses only
the `ollama` CLI, Ollama HTTP through `curl`, `nvidia-smi`, and reads of
sysfs/procfs/systemd state. No Ledger code. It is not L8 and produces no B.

Fixed choices and why:

- Prompt: the registered warm-up prompt (`prereg:438`), which is never a
  scored prompt (`prereg:208-211`), so the 36 measured prompts stay unseen.
- Request: the registered options (`prereg:188-194`): `num_ctx` 8192, `seed`
  1, `temperature` 0, `num_predict` 400, `num_gpu` -1, `keep_alive` "10m",
  streaming, `raw` false, one request at a time, 120 s limit.
- Shape: 60 s unloaded idle; one cold request; back-to-back requests for
  300 s (the warm-up ceiling, `prereg:423`); 36 more requests (the scored
  request count, `prereg:194`); 60 s idle with the model resident; one request
  (`prereg:431-433`); unload; 300 s unloaded tail. Duration is TO BE MEASURED;
  about 17 minutes if a request takes what it took on Windows.
- GPU sampler at **250 ms**, not the 1 s the brief names (P3). The registered
  sampler runs at 250 ms (`prereg:323`), and the gap limits, the 1 s edge
  exclusion and the 2 s settle cannot be re-derived from 1 s samples. Setting
  `LOOP="-l 1"` follows the brief exactly; those three rows of section 5 then
  stay TO BE MEASURED until the port's `gpu-smoke`, after approval.
  `nvidia-smi` has no sample-count option for this loop ("Probe until
  Ctrl+C", local `--help`), so the script stops it with SIGTERM at the end of
  the idle tail. Whether the last rows are flushed on SIGTERM is UNVERIFIED;
  a cut final row costs only idle samples and must be reported, not repaired.

Before running: charger in; apps closed as for a session; GPU at or under
40 C; then `sudo systemctl stop auto-power-profile.timer`. Afterwards:
`sudo systemctl start auto-power-profile.timer`. Save the block below as
`scratchpad/linux-probe/loaded-probe.sh` and run `bash
scratchpad/linux-probe/loaded-probe.sh` from the repository root.

```bash
#!/usr/bin/env bash
# EXPLORATORY Linux loaded probe for Amendment 5. NOT EVIDENCE for L8/L9/L10.
set -u
MODEL=ledger-judge-qwen3-4b-8k
URL=http://127.0.0.1:11434
LOOP="-lms 250"          # brief: LOOP="-l 1"
OUT=scratchpad/linux-probe/loaded-$(date +%Y%m%dT%H%M%S)
FIELDS=timestamp,pstate,clocks.current.sm,clocks.current.memory,power.draw,enforced.power.limit,temperature.gpu,memory.used,memory.total,utilization.gpu,clocks_event_reasons.active

[ "$(cat /sys/class/power_supply/ACAD/online)" = 1 ] || { echo "REFUSE: charger not online"; exit 2; }
[ "$(systemctl is-active auto-power-profile.timer)" = inactive ] || { echo "REFUSE: stop auto-power-profile.timer first"; exit 2; }
PS_JSON=$(curl -sS "$URL/api/ps") || { echo "REFUSE: Ollama not reachable"; exit 2; }
case "$PS_JSON" in *'"name"'*) echo "REFUSE: a model is loaded"; exit 2;; esac
mkdir -p "$OUT/req" && cp "$0" "$OUT/loaded-probe.sh"

cat > "$OUT/body.json" <<'EOF'
{"model":"ledger-judge-qwen3-4b-8k","prompt":"Wake calibration: Explain how a computer executes a program, in about 300 words. Use concrete examples and complete sentences. Continue until the explanation is complete.","stream":true,"raw":false,"keep_alive":"10m","options":{"num_ctx":8192,"seed":1,"temperature":0,"num_predict":400,"num_gpu":-1}}
EOF

phase() { echo "$1,$EPOCHREALTIME" >> "$OUT/phases.csv"; }
state() {  # $1 = label
  { echo "## $1 $EPOCHREALTIME $(date '+%Y-%m-%d %H:%M:%S %z')"
    echo "ac_online=$(cat /sys/class/power_supply/ACAD/online)"
    echo "battery=$(cat /sys/class/power_supply/BAT1/status) $(cat /sys/class/power_supply/BAT1/capacity)"
    echo "ppd=$(powerprofilesctl get)"
    echo "platform_profile=$(cat /sys/firmware/acpi/platform_profile)"
    echo "timer=$(systemctl is-active auto-power-profile.timer)"
    echo "nvidia_powerd=$(systemctl is-active nvidia-powerd.service)"
    grep -E '^(MemTotal|MemFree|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo
  } >> "$OUT/state.txt"
  curl -sS "$URL/api/ps" > "$OUT/api-ps-$1.json"
  ollama ps > "$OUT/ollama-ps-$1.txt" 2>&1
  nvidia-smi --query-compute-apps=timestamp,pid,process_name,used_gpu_memory --format=csv > "$OUT/compute-apps-$1.csv" 2>&1
}
req() {  # $1 = label
  local t0=$EPOCHREALTIME rc
  curl -sS -N --max-time 120 -H 'Content-Type: application/json' -d @"$OUT/body.json" -o "$OUT/req/$1.ndjson" "$URL/api/generate"; rc=$?
  echo "$1,$t0,$EPOCHREALTIME,$rc" >> "$OUT/requests.csv"
}
host_loop() {
  local ac pp k v _ mem
  while :; do
    read -r ac < /sys/class/power_supply/ACAD/online
    read -r pp < /sys/firmware/acpi/platform_profile
    while read -r k v _; do [ "$k" = MemAvailable: ] && mem=$v; done < /proc/meminfo
    printf '%s,%s,%s,%s\n' "$EPOCHREALTIME" "$ac" "$pp" "$mem"
    sleep 1
  done
}

# One-time identity record (also re-captures the 18:08 snapshots, now with AC state).
{ uname -r; cat /etc/os-release; cat /proc/driver/nvidia/version
  echo "session=${XDG_SESSION_TYPE:-unset}"
  cat /sys/devices/system/cpu/cpufreq/policy*/scaling_driver | sort -u
  cat /sys/devices/system/cpu/cpufreq/policy*/scaling_governor | sort -u
  cat /sys/devices/system/cpu/cpufreq/policy*/energy_performance_preference | sort -u
  cat /sys/firmware/acpi/platform_profile_choices
  for f in /proc/driver/nvidia/gpus/*/power; do echo "## $f"; cat "$f"; done
} > "$OUT/identity.txt" 2>&1
nvidia-smi -q > "$OUT/nvidia-q.txt" 2>&1
nvidia-smi --query-gpu=name,driver_version,memory.total,power.default_limit,power.max_limit,enforced.power.limit,clocks.max.sm,clocks.max.memory --format=csv > "$OUT/hardware.csv" 2>&1
ollama --version > "$OUT/ollama-version.txt" 2>&1
curl -sS "$URL/api/version" > "$OUT/api-version.json"
curl -sS "$URL/api/tags" > "$OUT/api-tags.json"
curl -sS "$URL/api/show" -d "{\"model\":\"$MODEL\"}" > "$OUT/api-show.json"
ollama show "$MODEL" --parameters > "$OUT/show-parameters.txt" 2>&1
ollama show "$MODEL" --modelfile > "$OUT/show-modelfile.txt" 2>&1
journalctl -u ollama -b 0 --no-pager -o short-iso | grep -E 'server config|Listening|inference compute' > "$OUT/ollama-journal-start.txt" 2>&1

nvidia-smi --query-gpu=$FIELDS --format=csv $LOOP -f "$OUT/gpu.csv" & GPU_PID=$!
nvidia-smi pmon -d 1 -s um -o DT -f "$OUT/pmon.txt" & PMON_PID=$!
host_loop > "$OUT/host.csv" & HOST_PID=$!
trap 'kill $GPU_PID $PMON_PID $HOST_PID 2>/dev/null' EXIT

phase idle_unloaded; state 0-preload; sleep 60
phase cold; req cold; state 1-loaded
phase warm_300s; end=$((SECONDS+300)); n=0
while [ "$SECONDS" -lt "$end" ]; do n=$((n+1)); req "$(printf 'w%03d' "$n")"; done
phase block_36; for i in $(seq 1 36); do req "$(printf 's%02d' "$i")"; done
phase idle_resident; state 2-after-load; sleep 60
phase after_idle; req after-idle-60s; state 3-after-idle
phase unload; ollama stop "$MODEL"; state 4-unloaded
sleep 300
phase end; state 5-end
journalctl -u ollama -b 0 --no-pager -o short-iso --since "-30min" > "$OUT/ollama-journal-run.txt" 2>&1
kill $GPU_PID $PMON_PID $HOST_PID 2>/dev/null; wait 2>/dev/null
( cd "$OUT" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS )
echo "done: $OUT"
```

What it records, and the item each output decides:

| Output | Decides |
|---|---|
| `gpu.csv` inside request intervals from `requests.csv`, minus 1 s at each edge | Memory-clock pin (4.11); P-state and SM clock under load |
| `gpu.csv` `clocks_event_reasons.active` | Throttle-bit allow-set (section 5) |
| `gpu.csv` `temperature.gpu` | Maximum under a full-run-length load; heating span; cooldown time to 40 C in the tail |
| `gpu.csv` `memory.used` | Pre-load value; post-unload plateau and settle time (4.10); loaded range, exploratory only |
| `gpu.csv` timestamps | Gap maximum and share of time in gaps over 1 s at 250 ms |
| `gpu.csv` `utilization.gpu` in the first minute | Idle-check feasibility |
| `gpu.csv` `power.draw`, `enforced.power.limit` | Draw profile and limit movement; RECORD-ONLY |
| `pmon.txt` | Whether per-process utilisation exists on this GPU; process names and types; the non-Ollama idle value (4.9) |
| `compute-apps-*.csv` | Whether Ollama's runner is listed, under what name, with what memory (4.8, 4.9) |
| `ollama-ps-*.txt`, `api-ps-*.json` | `ollama ps` layout on 0.40.16; processor split and size, exploratory |
| `req/*.ndjson` final records | Field presence (`eval_count`, `eval_duration`, `prompt_eval_cached_count`); cold wall time against 120 s; exploratory decode rates |
| `host.csv`, `state.txt` | Profile and AC persistence with the timer stopped; `MemAvailable` minimum |
| `identity.txt`, `hardware.csv`, `nvidia-q.txt` | Kernel, driver, GPU name, limits on AC; Dynamic Boost support |
| `api-tags.json`, `show-*.txt`, `api-show.json` | Digests and parameter list (4.3) |

Optional second pass, only if the owner wants evidence for J4: repeat once
after `sudo systemctl stop nvidia-powerd.service` (start it again
afterwards), with the GPU back at or under 40 C. One pass per arm cannot
measure between-session noise; it shows only whether limit, draw and rate
differ grossly.

The agent reads the output afterwards without touching the GPU. Decode rates
from this probe are exploratory and never become B.

## 9. Build changes the port will need (no code in this amendment)

Details and line references are in the audit; this is the list the approved
text will bind.

1. Linux host sampler emitting the existing host keys (`audit:63-66`),
   replacing every row of `audit:44-57`: AC, both profile strings,
   `MemAvailable`, `/proc/stat` CPU, idle time, null foreground. One
   long-lived process; no per-sample process spawn for a registered channel.
2. Contract (`contract:150-185`): new registration reference; Ollama
   versions; model digest; driver; kernel release (new field); power identity
   fields in place of `power_scheme_guid`; `nvidia-powerd` state (new);
   model-store pins (new); server-settings hash (new); pre-load bounds;
   memory clock.
3. `GuardParameters` validation requires integer fields to be at least 1
   (`contract:125-126`), so a pre-load minimum of 0 cannot be expressed today.
4. Settle wait and preflight use both pre-load bounds
   (`src/ledger/perf_protocol.py:247-262`; `audit:285-287`).
5. Per-process GPU channel (`pmon`) and compute-apps reading; Ollama
   identity by control group in place of `--ollama-exe` (`audit:115`).
6. GPU sampler field list gains `enforced.power.limit` as record-only
   (`src/ledger/perf_telemetry.py:28-38`); a new Linux fixture directory from
   owner recordings, leaving `owner-20261016` frozen (`audit:148`, `:306`).
7. Preflight additions: timer inactive, `nvidia-powerd` state, kernel
   release, kernel-module version string, server-settings hash.
8. Conditions snapshot and process snapshot without PowerShell
   (`audit:72-73`); deny-list file, name rule and self-exclusion rule
   (`audit:79-92`); allowlist path rule (`audit:75`).
9. Capture-pins power hash per 4.5 (`audit:74`); host-smoke identity shape
   (`audit:57`).
10. Dry-run fake and tests with fakes only (`audit:149-150`); which existing
    tests are frozen is the owner's list.
11. A Linux owner runbook beside the PowerShell one (`audit:116`, `:144`).
12. ADR-022 mirrors the registration (`prereg:47`). It still says Windows at
    `docs/adr/022-performance-gate.md:113`, `:209`, `:231`, `:234`, `:360`.
    Not edited here; owed at or after approval.

Added in revision 2, from the probe:

13. `ollama ps` parser for the seven-column 0.40.16 layout, with `RUNNER`
    pinned (`collector:110-158`; section 6). The dry-run fake emits six
    columns (`src/ledger/perf_fake.py:280`) and changes with it.
14. Reason-mask rule per 4.12 in place of the run-wide `bits & ~0x5` test
    (`gate:430-432`), as ruled (O1); named reason fields added to the GPU
    sampler.
15. Pre-load settle rule per 4.10 (`protocol:246-262`), as ruled (O2).
16. `nvidia-powerd` inactive: preflight refusal, per-sample state without a
    per-sample process, start and end of run (4.5). This replaces "state
    active" in items 2 and 7 above.
17. Enforced-limit pin of 60.00 W at preflight and per GPU sample, as ruled
    (O5; 4.5). The field joins the sampler as in item 6, as a guard channel
    instead of record-only.
18. `pmon` channel parser: skip repeated `#` header lines, read `-` as "no
    value", key rows by pid; identity by control group with `llama-server` as
    the expected GPU process; compute-apps read at preflight, after load and
    at the end (4.8, 4.9).
19. Executable pin covers `/usr/local/bin/ollama`,
    `/usr/local/lib/ollama/llama-server` and the backend library directory
    (4.2).
20. `memory_clock_mhz` 8001, `preload_memory_max_mib` 64 and a pre-load
    minimum of 0 in the contract (`contract:97-99`; item 3 above).
21. Rehearsal support for the owner's O6 condition: a rehearsal run in which
    the owner starts a foreign GPU workload during a measured request, with
    the `pmon` rows and the guard outcome retained (4.9). The run is never
    evidence.

## 10. Approval procedure

1. Done: the owner read revision 1 and ran the loaded probe twice
   (section 2.4).
2. Done in this revision: the agent read the probe output, filled each
   TO BE MEASURED cell it answers, and copied the evidence to `E/` with every
   hash recorded (Appendix A). Two sections were redrafted instead of filled
   because the probe contradicts the rule as worded: 4.10 (settle rule) and
   4.12 (reason mask).
3. Done on 2026-11-11: the owner ruled on O1 to O8 and accepted the
   carried-over items (sections 11.2, 11.3). The agent wrote the rulings into
   this file on the owner's instruction, including the status line.
4. Remaining: the owner reads this file and commits it and `E/` together, as
   `852e000` did for the pre-registration. The agent does not commit.
5. Only then does the port start, bound to that commit. Capture-pins,
   contract and manifest are built on the ported code; the values this file
   still marks TO BE MEASURED are measured in the owner-run smokes and
   rehearsals named beside them; L8 follows.

Once committed, this file authorises the port and the owner-run smokes and
rehearsals it names, including the foreign-workload rehearsal of 4.9. It does
not authorise the agent to run a measurement or to commit.

## 11. Judgement calls

### 11.1 Decided by the owner on 2026-11-11, after the probe

Given to the agent as instructions after the probe. Where one of them could
not be applied as worded, the ruling in 11.2 settles it.

| # | Decision | Evidence | Status in this file |
|---|---|---|---|
| J4 | `nvidia-powerd` stopped for every session; preflight refuses unless inactive; state per host sample; change mid-run exit 2; session procedure stops and restarts it with the timer | Arm 1: limit moves 60.00-75.00 W, `0x24` in the decode window of 14 of 92 requests, 7001 MHz in 11, 73 C. Arm 2: 60.00 W fixed, P0 / 8001 MHz / `0x4` in all 1,306 decode-window samples, 66 C (2.4) | Written into 4.5. Per-sample mechanism TO BE MEASURED at `host-smoke` |
| J11 | Memory-clock pin 8,001 MHz, replacing 8,201 | One value in 1,306 decode-window samples of arm 2 | Written into 4.11 |
| J16, part | Run temperature guard stays 70 C; no raise | Arm 2 maximum 66 C, plateau | Written into section 5 |
| J9, J10 | Pre-load `memory.used` at most 64 MiB; no lower bound | 12 MiB in 482 pre-load samples; post-unload plateau 12 MiB in both arms, after two 102 MiB samples within the first second in arm 1 (`arm1/gpu.csv:2727-2728`) | Written into 4.10. "After the existing settle rule" could not be applied; ruled in O2 |
| J8 | Competing-work guard defined on per-process `pmon` rows | `llama-server` reports numeric `sm`; `gnome-shell` reports `-` (2.4, item 6) | Written into 4.9 as a qualified guard; accepted with a condition in O6 |
| New | Enforced power limit pinned at 60.00 W; default 60 W and maximum 75 W readable | 60.00 W in all 3,746 samples of arm 2; `hardware.csv:2` | Written into 4.5. The per-sample check was an agent addition; accepted in O5 |
| New | Arm 1 kept as evidence; neither arm's decode rates become B | - | `E/`, 4.5 |
| Instruction | "Every other validity rule ... unchanged", including "thermal slowdown invalidates" | Arm 2 carries the thermal-slowdown bit outside decode in every load and after every generation (2.4, item 1) | **Not applicable as worded; replaced by the ruling in O1** |

Settled by the probe without a decision being needed: J1 (the probe records
Ubuntu 26.04.1, `identity.txt:2-5`), J6 (the six-parameter list is what
`ollama show --parameters` prints, `show-parameters.txt:1-7`), J15 (the probe
ran at 250 ms).

### 11.2 Ruled by the owner, 2026-11-11

These were the open items of revision 2. O1 to O7 are accepted as the agent
recommended; O6 carries a condition and O8 a prediction, both in the owner's
words.

| # | Question | Ruling | Where it is written |
|---|---|---|---|
| O1 | Reason-mask rule: the registered run-wide rule cannot be met on this driver | **Accepted as recommended.** The thermal-slowdown bit invalidates only inside decode windows of warm-up and scored requests; any bit outside `0x25` invalidates anywhere; the 70 C limit is unchanged | 4.12; section 9, item 14 |
| O2 | Pre-load settle rule: the existing rule would have refused one of two observed unloads | **Accepted as recommended.** The pre-load window starts after 2 s of consecutive samples at or under 64 MiB | 4.10; section 9, item 15 |
| O3 | Request timeout 120 s is 2.2 times the slowest cold request seen (54.31 s), not ten times | **Accepted as recommended.** 120 s stays. A post-reboot cold load with the daemon stopped is measured in rehearsal before L8; over 60 s brings the question back to the owner. 60 s is half the limit, a trigger the agent chose and the owner accepted, not a registered value | Section 5, timeout row; section 14 |
| O4 | Warm-up minimum of 90 s: its stated reason (twice the heating span) is false on Linux, where the span is about 274 s | **Accepted as recommended.** The numbers stay; the reason is restated | Section 5, warm-up row |
| O5 | Enforced limit equal to 60.00 W in every GPU sample, as a guard | **Accepted.** Any other value in any sample is exit 2 | 4.5, rule 3; section 9, item 17 |
| O6 | Qualified competing-work guard: `prereg:367-369` needs explicit owner acceptance because foreign CUDA detection is not demonstrated | **Accepted, with this condition:** "Rehearsal must include a deliberate foreign GPU workload, run while a measured request is in progress, to show pmon detection; until shown, the guard stays qualified and its limit is published." | 4.9; section 9, item 21; section 14 |
| O7 | Scope: the gate measures the 60 W-capped configuration, about 1.7 % slower in the probe than the Dynamic Boost one | **Accepted.** | 4.5; section 5, scope row |
| O8 | One revised prediction after the probe | **Owner prediction:** "Within-session CV at or under 1% is expected with nvidia-powerd stopped. Session spread above 3% (AMBER) remains the main risk, especially for post-reboot sessions." The original rows are kept | Section 7 |

### 11.3 Carried over from revision 1

On 2026-11-11 the owner accepted J2, J3, J5, J7, J9, J10, J12, J13, J14, J17,
J18 and J19 as proposed. Each row below shows its state. J16 was not named in
that ruling: its three contested parts are ruled (70 C in 11.1, the timeout
in O3, the warm-up minimum in O4), and its other rows stand as written in
section 5 of the approved text.

| # | Proposal | Alternative |
|---|---|---|
| J1 | **Settled by the probe record.** Register Ubuntu 26.04.1, not 22.04 (4.1) | None; 22.04 is not what is installed |
| J2 | **Accepted, 2026-11-11.** Kernel release pinned for the whole campaign; change refuses and restarts from L8 (4.1) | Record only, with AMBER on change. Cheaper to live with, but leaves a kernel change inside the session-spread figure |
| J3 | **Accepted, 2026-11-11.** Power condition is the `balanced` + `balanced-performance` pair with the timer stopped, read back every second (4.5) | None proposed; `performance` is not reachable on this firmware (OWNER-REPORTED) |
| J4 | **Decided otherwise, 11.1.** Revision 1 proposed: `nvidia-powerd` stays active and pinned; enforced limit and draw record-only | The owner chose this alternative: stop it for sessions |
| J5 | **Accepted, 2026-11-11.** All four model digests refuse on change, including `nomic-embed-text` (4.3) | Demote `nomic-embed-text` to record-only; it cannot affect decode |
| J6 | **Settled by the probe record.** Judge acceptance is the six-parameter list, not "only `num_ctx`" (4.3) | None; the brief's wording cannot be met by a correctly built model |
| J7 | **Accepted, 2026-11-11.** Server-settings hash is a refusing pin (4.2) | Log only, as `prereg:199` literally says |
| J8 | **Decided, 11.1; qualified guard accepted with a condition, O6.** Competing-work signals per 4.9 | - |
| J9 | **Decided, 11.1; accepted again 2026-11-11.** Pre-load upper bound 64 MiB (4.10) | 128 MiB: admits 116 MiB instead of 52 MiB of unseen allocation, fewer false refusals if the idle floor moves; still under half the smallest model's weights |
| J10 | **Decided, 11.1; accepted again 2026-11-11.** No pre-load lower bound (4.10) | Keep a nominal floor; it would have no stated failure meaning |
| J11 | **Decided, 11.1: 8,001 MHz.** Memory clock bound by the single-value rule (4.11) | Allowed set of values; not needed with the daemon stopped |
| J12 | **Accepted, 2026-11-11.** `MemAvailable` for the 3 GiB floor; `MemFree` recorded (4.6) | - |
| J13 | **Accepted, 2026-11-11.** Deny list matches `exe` basename or `comm`, case-sensitive, with the self-exclusion rule (4.8) | - |
| J14 | **Accepted, 2026-11-11.** Ollama identified by control group, with `llama-server` as the GPU process (4.8) | Service main PID and children |
| J15 | **Settled: the probe ran at 250 ms.** | - |
| J16 | **Not named in the ruling of 2026-11-11.** Every "Carries" row of section 5 as updated in revision 2. 70 C is decided (11.1); the 120 s timeout and the 90 s warm-up minimum are ruled in O3 and O4 | Re-open any row |
| J17 | **Accepted, 2026-11-11.** Predictions in section 7; the one revision is the owner's (O8) | - |
| J18 | **Accepted, 2026-11-11.** Session type and display configuration recorded, not pinned (4.1) | Refuse unless Wayland |
| J19 | **Accepted, 2026-11-11.** Owner holds the kernel-module and kernel packages for the campaign (4.4) | Leave unattended upgrades on and accept preflight refusals |

## 12. Where this draft departs from the brief

- **P1.** The brief says Ubuntu 22.04. The machine is Ubuntu 26.04.1 LTS.
- **P2.** `ollama show --parameters` will not show "only `num_ctx 8192`"; the
  layer on disk has six parameters, five inherited from the base model.
- **P3.** The probe samples at 250 ms, not 1 s; one variable restores 1 s.
- **P4.** "Driver pinned and held" is true of one metapackage. The package
  that carries the kernel module is not held, and unattended upgrades are on.
- **P5.** Agreed that a kernel change refuses. Made precise: one value pinned
  in the contract for the campaign. A value re-recorded at each session start
  would make every session self-consistent and catch nothing.
- **P6.** The brief has no decision for the competing-work guard, which has no
  Linux signal source yet. Section 4.9 proposes one and leaves the fallback to
  the owner.
- **P7.** "Charger on" and "no model loaded" are not recorded in the traces;
  the timer stop and the reboot are confirmed by timestamps (2.1).
- **P8.** The evidence directory is gitignored. Resolved in revision 2: the
  files are copied to `E/` and every hash is in Appendix A.
- **P9.** A dependency, not a disagreement: the registered profile pair is
  the script's failure path. If a firmware, kernel or daemon update makes
  `performance` succeed, the machine will sit in a different state on AC and
  preflight will refuse until the owner sets the pair by hand or amends.

Revision 2, against the post-probe instruction and the analysis supplied
with it. Every figure in that analysis was recomputed from the files; all but
one are confirmed.

- **R1.** "Every other validity rule ... unchanged; thermal slowdown
  invalidates" cannot be applied. With the daemon stopped the
  thermal-slowdown bit is still set in every model load and for about 16 s
  after every generation, at temperatures down to 38 C, and the registered
  rule is run-wide. Section 4.12 gives the scoped rule the owner accepted
  (O1).
- **R2.** "Read after the existing settle rule" is not enough. The existing
  rule settles on the first in-bound sample; arm 1 then shows 102 MiB twice.
  Section 4.10 gives the 2 s rule the owner accepted (O2).
- **R3.** After unload, arm 1 has two 102 MiB samples, at 0.73 s and 0.98 s
  (`arm1/gpu.csv:2727-2728`). The analysis supplied with the instruction
  counted only the first; every statement in this file uses two.
- **R4.** "13 of 92 requests with any non-P0 sample" is correct. The count
  that decides validity is different: 14 of 92 requests have a `0x24` sample
  inside the decode window. Three of them (`w034`, `s01`, `s19`) carry it
  while in P0, which a P-state count misses.
- **R5.** "Host sampler records it per sample" cannot be done with
  `systemctl is-active` without starting a process every second, which
  section 9 item 1 rules out for a registered channel. The source is left
  TO BE MEASURED; the enforced-limit check (O5, accepted) covers the gap.
- **R6.** The arms are one pass each with run order confounded. The decision
  to stop the daemon is supported without the rate comparison; the 1.7 %
  figure is exploratory.
- **R7.** Two consequences the instruction does not mention: the 120 s
  timeout margin (O3) and the warm-up rationale (O4). Both are now ruled.
- **R8.** A dependency: both units are enabled, so `nvidia-powerd` and the
  timer are running again now and after every reboot. Sessions fail preflight
  until both are stopped.

## 13. UNVERIFIED

Resolved by the probe and removed from this list: the loaded memory clock,
P-state, reason masks, temperature, draw, enforced limit and sampler gaps for
the two passes; Dynamic Boost support; `pmon` support and what `pmon` and
compute-apps list; which process holds the GPU; the post-unload `memory.used`
plateau; that a resident model allocates far more than the bound; the
`ollama ps` layout; `/api/tags`, `/api/version` and `ollama --version` as the
server reports them; the SIGTERM flush; presence and values of the
cached-token count for a repeated prompt.

Still UNVERIFIED:

- What the driver means by the SW thermal slowdown reason on this machine,
  why it is set at 38 C in P3, and whether the named reason fields agree with
  the mask (4.12). The NVML header consulted is not tied to driver 595.99.02.
- The meaning of the two clock-event counters (section 5, last row).
- The cause of the two 102 MiB samples after unload in arm 1, how often that
  happens and how long it can last (4.10).
- Why the arm 1 cold request spent 20 s on a 41-token prompt with the GPU in
  P3; whether a post-reboot cold load behaves the same with the daemon
  stopped; whether 120 s is enough for it (O3).
- Any effect of `nvidia-powerd` on decode rate or run-to-run variation as a
  measured quantity: one pass per arm, order confounded.
- Whether stopping `nvidia-powerd` removes its control-group directory, and
  so whether that path can serve as the per-sample signal (4.5).
- Whether `pmon` reports a numeric utilisation for a non-Ollama process doing
  work on this GPU. Detection of a foreign CUDA workload. Both stay
  UNVERIFIED, and the guard stays qualified, until the rehearsal the owner
  required in O6 shows detection (4.9).
- Readability of `/proc/<pid>/cgroup` for a live `llama-server` child and for
  the one-row pid at load (4.8).
- Sensitivity and false-alarm rate of the 64 MiB bound beyond two unloads and
  two idle minutes.
- That 66 C is the plateau at other ambient temperatures; ambient was not
  recorded. Cool-down time between runs of one session.
- Persistence of the profile pair, the stopped timer and the stopped daemon
  over a multi-hour session; whether power-profiles-daemon rewrites
  `platform_profile`.
- GPU sampler gaps with the collector running; host sampler gaps of the
  ported sampler. The probe's host loop is not that sampler.
- `num_gpu=-1` when the model does not fit; why the runner gets
  `--flash-attn auto` while the server logs `OLLAMA_FLASH_ATTENTION:false`.
- Cached-token behaviour for the registered unique prompts (the probe
  repeated one prompt); the prefill arm on Linux.
- Decode-interval alignment inside a request: the 1 s edge exclusion is still
  the registered fallback (`prereg:405-408`).
- AC during the two 18:12 and 18:38 idle trace windows (OWNER-REPORTED);
  firmware EIO as the cause of the failed `performance` profile.
- Why the judge digest differs from Windows.
- That `MemAvailable` is the analogue of the Windows counter; adequacy of
  3 GiB (the probe minimum was 9.68 GiB, far from the floor).
- Whether external display ports are wired to the NVIDIA GPU; whether a fan
  mode reading exists.
- The server-settings hash, the backend-library hash and the frozen `pmon`
  allowlist, until capture-pins.
- 8B residency and the L9 `num_gpu` controls on Linux.
- All L8/L9/L10 results.

## 14. Still TO BE MEASURED, and where

| Value | How, after approval |
|---|---|
| Cold wall time of a post-reboot load with the daemon stopped | First post-reboot owner rehearsal on the ported code; compare with 120 s (O3) |
| Frequency and duration of the post-unload `memory.used` transient | At least ten unloads in owner rehearsal; `vram_settle` wait records (4.10) |
| Per-sample source for the `nvidia-powerd` state | `host-smoke`, once with the unit stopped and once active (4.5) |
| Host sampler gaps; GPU gaps with the collector running | `host-smoke`, `gpu-smoke` (section 5) |
| Agreement of named reason fields with the raw mask | `gpu-smoke` under load (4.12) |
| Control group of a live `llama-server` and of the short-lived pid at load | First owner-run smoke with a model loaded (4.8) |
| Cool-down time to 40 C between runs; persistence of power state over a session | First full rehearsal session |
| SHA-256 of the backend library directory; server-settings hash; frozen `pmon` allowlist; the four digests as the pin | Capture-pins (4.2, 4.3, 4.9) |
| Deny list contents | Owner closed-app check; `OWNER_REVIEWED` before real sessions (4.8) |
| Expected residency and loaded whole-GPU interval | Frozen from valid Linux L8 runs (`prereg:499-509`) |
| 8B residency; `num_gpu` control eligibility | Owner-approved exploratory step before L9 (section 5) |
| `pmon` detection of a deliberate foreign GPU workload | Owner rehearsal, with the workload running while a measured request is in progress (owner ruling O6; 4.9). Until it is shown the guard stays qualified and its limit is published |

## Appendix A. SHA-256 of every file in the evidence folder

Paths are relative to `E/` (`docs/results/evidence/linux-probe-20261111/`).
Generated on 2026-11-11 with `find . -type f -print0 | sort -z | xargs -0
sha256sum` inside the copy; the same command inside
`scratchpad/linux-probe/` gives a byte-identical listing (269 entries).

```text
a6fe9ec6e26a38d99fca418b69826e0238b7a2bb319ff05eb153a6fcfd1fa28d  loaded-20261111T210500/api-ps-0-preload.json
a3ae1bc8a044ded410a0d43671607ac77e9feab831eb452ec3ebeb9cbef23f13  loaded-20261111T210500/api-ps-1-loaded.json
e973b08ec52c36ce566a6af230755d7f1c3f7ee4da5dd21e41aa14e5fd447e5c  loaded-20261111T210500/api-ps-2-after-load.json
b4388aaacd7a351f84353a6cd51388a769d9f19392f7b2ad43f162082e9e9a81  loaded-20261111T210500/api-ps-3-after-idle.json
a6fe9ec6e26a38d99fca418b69826e0238b7a2bb319ff05eb153a6fcfd1fa28d  loaded-20261111T210500/api-ps-4-unloaded.json
a6fe9ec6e26a38d99fca418b69826e0238b7a2bb319ff05eb153a6fcfd1fa28d  loaded-20261111T210500/api-ps-5-end.json
8c53438cc74b8f861acd7543d2dc804b0ba7502009b3a6fd922034a683148e06  loaded-20261111T210500/api-show.json
c8297729d0e170945eb48ce13cf01ccfabcf29a6a3fd1a124cfe7c4b924bdd87  loaded-20261111T210500/api-tags.json
d08fbf1a7a1f1d21f83de452346b795b32ecd448b8ad5479144768bcedd23665  loaded-20261111T210500/api-version.json
3f7b82bf7f13e567eb24d062f250b524b11aa8aba308e6dbb9c68cfb529d6c56  loaded-20261111T210500/body.json
a75d58d1ba22902d0035f57c5b2a8229fa90ec9121e673902f3e396e3139affd  loaded-20261111T210500/compute-apps-0-preload.csv
f7984aae81aca6805531a5fc8da663f952d7eedec799580229cb04092262afed  loaded-20261111T210500/compute-apps-1-loaded.csv
f3c4924890f813ec6094757c54639bdb57f94ec78450a6b5832ec92b8142df79  loaded-20261111T210500/compute-apps-2-after-load.csv
a9fd264c515a987fec1af563ea19306e5e13cfbb5351ba1401c55453a88020e5  loaded-20261111T210500/compute-apps-3-after-idle.csv
a75d58d1ba22902d0035f57c5b2a8229fa90ec9121e673902f3e396e3139affd  loaded-20261111T210500/compute-apps-4-unloaded.csv
a75d58d1ba22902d0035f57c5b2a8229fa90ec9121e673902f3e396e3139affd  loaded-20261111T210500/compute-apps-5-end.csv
61fe5f3eff09b8bdf905d6ca57ee2c5a20c5b4c35b38ae153673a847e6a93f55  loaded-20261111T210500/gpu.csv
2bcca4174c110fcb6a5aea2709d24f7d5329c9715f325bcf27d4af145f9c4f0d  loaded-20261111T210500/hardware.csv
326da5ad94b9e647973e52ebb4f1d050ee5ede10dff624cb4c27bb000abd8eba  loaded-20261111T210500/host.csv
9a89deb7a19796bb7d3a96d5e054a15c78b5c106fad28d5c1991d039edb886e8  loaded-20261111T210500/identity.txt
0d4d26c6f7847ff59e525783b02501f137514e5205e7ad83a3b9494b88bde47b  loaded-20261111T210500/loaded-probe.sh
26661812b000a31d0f110ac7edcb858c9f1c192a94b5efc4baa7137fe0136717  loaded-20261111T210500/nvidia-q.txt
851aa3e783b46dcb7c6b6fde770691a84989d0d76986487fe768b67ff5affbf1  loaded-20261111T210500/ollama-journal-run.txt
e2d74945a14a512f454a0a464d459bb1b6796f88027fcbeb32b377e30517b6ac  loaded-20261111T210500/ollama-journal-start.txt
5afa09229b3b77bf40e327b47400ebb2c2db2ccd95aed96f020f1b9e3c688143  loaded-20261111T210500/ollama-ps-0-preload.txt
5a6cf9abceeb953cd35d834d400894a70133e1118cece4efe8fe128abc33844e  loaded-20261111T210500/ollama-ps-1-loaded.txt
5a6cf9abceeb953cd35d834d400894a70133e1118cece4efe8fe128abc33844e  loaded-20261111T210500/ollama-ps-2-after-load.txt
5a6cf9abceeb953cd35d834d400894a70133e1118cece4efe8fe128abc33844e  loaded-20261111T210500/ollama-ps-3-after-idle.txt
5afa09229b3b77bf40e327b47400ebb2c2db2ccd95aed96f020f1b9e3c688143  loaded-20261111T210500/ollama-ps-4-unloaded.txt
5afa09229b3b77bf40e327b47400ebb2c2db2ccd95aed96f020f1b9e3c688143  loaded-20261111T210500/ollama-ps-5-end.txt
4c2b4408d02539926b9c304d2fb55f78ce31504fd9924ac0e3863d3d8bf9ac76  loaded-20261111T210500/ollama-version.txt
d405f4b9a6367411b40884ff6426acea34f7fa660e879a62223c51fca610ba38  loaded-20261111T210500/phases.csv
be8cb0367344aedbef0dc5f26a9bfb08e90b52787b77625a82f264879f9b223a  loaded-20261111T210500/pmon.txt
1ced279d3a3eff3e754a7e45119ba428bbd29410417e2e4f5fa5d5482cb31ae7  loaded-20261111T210500/req/after-idle-60s.ndjson
cbfa9a67ca32b446e977ff25d674e50fbf25213f8d1fcb77423a04622960d20b  loaded-20261111T210500/req/cold.ndjson
4982ec6e7f71790edb85c30940303f67564f8a6eedaf553a314dd23cbd22cb38  loaded-20261111T210500/req/s01.ndjson
361eff4880932de408c33fe0e8b7285f723f8b81b05a67552b9d0f7482844867  loaded-20261111T210500/req/s02.ndjson
b5887785064565e53a84253badc477d0e5a8d1c809ab997a305e4f8be274b33c  loaded-20261111T210500/req/s03.ndjson
ecaabeb3cda2e59b9b327e4ba265483add8804945982fddc07e2dc5b245413f3  loaded-20261111T210500/req/s04.ndjson
460ec3b534ed5f31a82d99b78b11c49b42ca4be51a3c2503f0928121231a76d7  loaded-20261111T210500/req/s05.ndjson
1f5a51ede53a2b605a078671029a11999b7a1df4774c9ae2e76ffc75858bf230  loaded-20261111T210500/req/s06.ndjson
35b58e54590e744fdf50e1e6ef4557f08e87dbcbd92a4fafb55f05b5c2d558f1  loaded-20261111T210500/req/s07.ndjson
1f04dde64b0dc94a1eb32a320b89dca249e038dfd33653bf8fa8fdfebd6949c6  loaded-20261111T210500/req/s08.ndjson
19a87114daace8d1ec591a52dbb07b07ec6ba386313d505fc148763a2779ccc3  loaded-20261111T210500/req/s09.ndjson
70948a9e2b60c3d90a6dd3b7711056794ebaae21d7ca666f54e9ab300c7bf04b  loaded-20261111T210500/req/s10.ndjson
5e67369b6eb00b27762b56f16504ae220bba477ccadf867ba22408055c66e4ca  loaded-20261111T210500/req/s11.ndjson
5ad0818b4f9602c229a1526d9b821bf50478370f1f53e76ea683e989b9c48842  loaded-20261111T210500/req/s12.ndjson
678324a810cf5b12b9029419d8e81fe54e00dc9801749023440556bc6c73040e  loaded-20261111T210500/req/s13.ndjson
18a9a7cb7567ae39adeb9df8c60d4ec5ad2360507eef667441c3f56501757837  loaded-20261111T210500/req/s14.ndjson
14e9cadbb0da2862b4556d7fa58ac50fff09921b310a585993c9f02f93621eee  loaded-20261111T210500/req/s15.ndjson
81114e4c8bb06561b90951388ca8db5f6545b55ac142b6b5d629d9e0bc7845c5  loaded-20261111T210500/req/s16.ndjson
636f8a2609b0527a3661f7bb0405957f0b012354896ac6f5eaa97eecfe47905f  loaded-20261111T210500/req/s17.ndjson
258cf4cb3b053786bb6db1c0a8045e7d4e72099be7d72d7ec9ae1b741ee5ffef  loaded-20261111T210500/req/s18.ndjson
1aae92bc76cd7dbc69a9355424f9d8c0a17c7fab80e38a55ee52bb1ba26d29ef  loaded-20261111T210500/req/s19.ndjson
7897e60493856ac5b91cb9a422ca8c75c080cb40f94f2a6e441be9d2ff016c23  loaded-20261111T210500/req/s20.ndjson
eca7bad993c4b24503bfa42791a800345000ebb21f11f319601f5b6d2e826478  loaded-20261111T210500/req/s21.ndjson
66e417832da1a78358246db52ee461407de0ecba82c80409cfa3aad479b097b2  loaded-20261111T210500/req/s22.ndjson
abd1ddd134f6e971f87afe12a7eb04548fd5e9ae0fd707695f3b9d657955c8fc  loaded-20261111T210500/req/s23.ndjson
dab87d9ee54e17c28e916b3f613a11ea84a4af26c4a505c67f51ff2ef962ec97  loaded-20261111T210500/req/s24.ndjson
56280af62667bd53d8c862ffb2beadfee09b728ae52510301ddeaf5c21a78a25  loaded-20261111T210500/req/s25.ndjson
3631c0fab3fb878b8ba3964c685028a328708d7f0a34cadc689dd0bfd34556ff  loaded-20261111T210500/req/s26.ndjson
b52907f92c35c0b780e1e0093a1c8e686b0e7adaf404edea818ee7d016b553c1  loaded-20261111T210500/req/s27.ndjson
aad4bdd46d409affe63322fe3f4e8bdc9aff7e91162c7f4fae22f58c27541de4  loaded-20261111T210500/req/s28.ndjson
bf647b2adbdd741e6d6cdd8a415d0e830581154b3079a10a0db382b2176c12f8  loaded-20261111T210500/req/s29.ndjson
341566c5733df26614d579283e5234399b10056208bf0c0e82970beb3c79b508  loaded-20261111T210500/req/s30.ndjson
99ba50622cc824b2f3b4ddf31f0790d54d37fcb1036b3e1469227e7ecd5f9a4c  loaded-20261111T210500/req/s31.ndjson
b679b4ce85dce662579656bb04de93931ef3820b6a806b7dae7bbd3c2c9e2f20  loaded-20261111T210500/req/s32.ndjson
bcf0eee73900dd6973b6b7a236594be6a94fe5379c79a4411b941fa976fa2cd1  loaded-20261111T210500/req/s33.ndjson
bbec2f7e8cd76ce30b608a4458f31573f40d7801a65479c3732d1912934a55d7  loaded-20261111T210500/req/s34.ndjson
9b9b56d105b97660b503f589fde42ea05e041d54d7e396307af11cf3e97adf66  loaded-20261111T210500/req/s35.ndjson
87ad02b48404d2faf9ac005f866ecbbe14466c6a33e3bf7e085e6c94a7fdcf64  loaded-20261111T210500/req/s36.ndjson
ee974987f8611f7abd2c399fd392223b917daee9a2a6dc2ea2fe5069b7c36c8d  loaded-20261111T210500/requests.csv
77a7b3fdc7a09905a22801111543e5f13f96f3219afe671b529384dcc3580519  loaded-20261111T210500/req/w001.ndjson
138496101f06ecfce75c12a064569146daf02da8920f7f4ca8608138d48e03d3  loaded-20261111T210500/req/w002.ndjson
324f28d41907b33e603c47c2126268dd39923ee79b3705f73015ceab23d36a6d  loaded-20261111T210500/req/w003.ndjson
e1991ccfd6cab99bc5a727e0af83890d4642d4ff3e85dead63ee8435269f2147  loaded-20261111T210500/req/w004.ndjson
5a4a365b66ca48381a1d4c8c28638038f7ea477f030d6de6bc654f0ee2c02451  loaded-20261111T210500/req/w005.ndjson
ad8f933e8700fc45ea49d1a933e759376dde63e0a5fff0c678ceb1ff9f0aa444  loaded-20261111T210500/req/w006.ndjson
a28e9622e7f74da463b712edc22a2da111eb50790666c2af7cf651decea56024  loaded-20261111T210500/req/w007.ndjson
c9402b113e75de278cd1d687f75ff06851c2380c19bdf5c1fe4381ead3fefd81  loaded-20261111T210500/req/w008.ndjson
4f13347f8e8ddc1773a3dc29741babd30fdd290ea5bb0c2f1197b12eabcd3643  loaded-20261111T210500/req/w009.ndjson
684eb24a60ad40a1ed6ab040b14eba02e08a3e681ef3d1b9f61809a345e37244  loaded-20261111T210500/req/w010.ndjson
acde722c138d706371f2dfd77584378f95fe132d0ca0b7b58936bfe28680eda7  loaded-20261111T210500/req/w011.ndjson
a30871ff75723790090a2415868ba69d5b642a80daf489f55b5377273d835151  loaded-20261111T210500/req/w012.ndjson
c9052e8eeaa2d75e130e125a534b77dabb604ef2b7858a4999ed71536d3824d4  loaded-20261111T210500/req/w013.ndjson
da12efd537873a3cf6bf589b00da30094e74dffa43bb07d6a8b9c816a5e8e06b  loaded-20261111T210500/req/w014.ndjson
e406859d749cb92e46025ca397a06827663609897bfd35af059a96fc0f147a49  loaded-20261111T210500/req/w015.ndjson
80220c7cf9a8d4ad5415d312432dba8919fb7280eee9abf3aae960536ee38684  loaded-20261111T210500/req/w016.ndjson
45a9f99454a6c3637d2fcaeaa2b9f7a67a184f2d793e0a82a8adb7b5b0787bd6  loaded-20261111T210500/req/w017.ndjson
e14040235d73ed16147e0dc65934557d6d7cc9b668695b4a2484b20423db8a70  loaded-20261111T210500/req/w018.ndjson
51759904afc92b7accab98ba9fef1a4fd0398ca1c9e1d22a2632baa70f8da61e  loaded-20261111T210500/req/w019.ndjson
b3c7fc5656cb78355132ddb5186862ff9b8a33323582c9532418fe0e5026f179  loaded-20261111T210500/req/w020.ndjson
3f0723803d5b09e6e0444e8d414cd595515aee29aa2f4931723c398d75c4ffaa  loaded-20261111T210500/req/w021.ndjson
ff86b82402d67da79b742021c0caf1c609a3c1faad3e66db20e1c28a7b37cf7e  loaded-20261111T210500/req/w022.ndjson
1707a6167fdf9f8c3e592d0aa53ec2bf33ef1aa3c46160ce47bf74f5c47a50dd  loaded-20261111T210500/req/w023.ndjson
5757482d43fb90dd2d04d0d466b4934c44363e619b617086a3d5ab26c2e95742  loaded-20261111T210500/req/w024.ndjson
1ffbb7324d3b39be788d85b7f3b2b79524c874f5f1a501035920e7073c41931f  loaded-20261111T210500/req/w025.ndjson
c76cb11c931b2ec932398cc8825e7aecf1449f84af387eb0d3e35d53ee444eb0  loaded-20261111T210500/req/w026.ndjson
493092f4fe3567dfe8727363232317d1e11b0fc8a7b9373e520e4fb17ec846dd  loaded-20261111T210500/req/w027.ndjson
b794812ff10db5cd9f59418dc17ed04f428c5fd2303cf5f77c174f331921290f  loaded-20261111T210500/req/w028.ndjson
7e43b696ef7af026bc345ebcf7bc69c6f6843fff021708c3ce0f942c3117b57d  loaded-20261111T210500/req/w029.ndjson
98090ed2e297de5ba00f6c475eb393b25df9230518731b3ddf3ad86586265abd  loaded-20261111T210500/req/w030.ndjson
f01b2d70fbeaf8e9c2b71b58c4d58f3a536d426b6a0b886ba864ce2f11d836bb  loaded-20261111T210500/req/w031.ndjson
3bafdfa90a3c387882e206ddc53b7860a3895f1241ed735ae382339f441b1881  loaded-20261111T210500/req/w032.ndjson
41bd38029d6c9dbf6c887b6fa28f71f7b13c38e940842edb35efa798e066e864  loaded-20261111T210500/req/w033.ndjson
6a555a283932e4e4ead1ed2550a902e190d21fbc0c14a853ddfaa6dc8247a70e  loaded-20261111T210500/req/w034.ndjson
2fc4c4eac956e880aac88c76004ff3edc4a13010b8fdf6d1b80c7a8cd1a97b63  loaded-20261111T210500/req/w035.ndjson
16f3c735aaff9790d59a5d3ccc7f4ed85f1e1f97b2b50543c54881824b5139ec  loaded-20261111T210500/req/w036.ndjson
4bee543fffbe3caa02b8a90d12c57b4ccf216cb07567b49b97186ee6774124d3  loaded-20261111T210500/req/w037.ndjson
6938015372531449cd1dd9b3575b677bd076023e9fe4231e85ad9f3f4fedd4e1  loaded-20261111T210500/req/w038.ndjson
63bcff59f167d4b3dcba7034dc858b5a59fa9ef90d5bc4512ba9b512f3de290c  loaded-20261111T210500/req/w039.ndjson
c804f86389cdb3751c5f21e7d62cfbffc93092856ec8bf094b62532a1adaa16d  loaded-20261111T210500/req/w040.ndjson
b99d4ebff8a95bba2cd6eb246f423864970afbd43b863c64c428ad2ab1ead830  loaded-20261111T210500/req/w041.ndjson
5cb40583e185cca3e5531fceacb7dd8d27f3a80778695dee50b875f516d7c415  loaded-20261111T210500/req/w042.ndjson
92abbc88cbd808d4220e6226170cd9832c4f8fb564332cec021a5e5fcb0414d4  loaded-20261111T210500/req/w043.ndjson
a619d867daa2e461c655886452204df0df05ab1f838281eed6a4466c230a8262  loaded-20261111T210500/req/w044.ndjson
980c2ab33959f9bd2d3851d7880d7178d6a72bd28fdec405496b1b2e3c69cbed  loaded-20261111T210500/req/w045.ndjson
df5b8348112b5ad3557a32606fa09fdfc57239dfac6aefc6460124d74486f0c4  loaded-20261111T210500/req/w046.ndjson
6703b88388182a62225f7be4b198d6015677ff295ab550b52005945bad9101a6  loaded-20261111T210500/req/w047.ndjson
cbdbab6cf4f5de5da870e102667537cfd102727bca9ba2966e95fe910d41b743  loaded-20261111T210500/req/w048.ndjson
bd63eba536c592e65904bdae4ace6476769deed72cc86028b1300047189fd720  loaded-20261111T210500/req/w049.ndjson
c0d36f91edebdf2865e39a4e8536af908a909f04e8b4834b85f1a0cc7eff9300  loaded-20261111T210500/req/w050.ndjson
ee090e107622a1caff54bfe2f6200ece6712aee7ded91edfdef83e9b957ab27e  loaded-20261111T210500/req/w051.ndjson
5eac880f23184789dbbf9a29873ba3acb1f10b575190aba6333efa3b2bc89e43  loaded-20261111T210500/req/w052.ndjson
454e1f3fb9343107be26a43afe832cd59b6a4c113fd25cf170c1f4d878b145f4  loaded-20261111T210500/req/w053.ndjson
630dfa188dc7e9f2fbf6dc5a1157b22cde9d919be2bccb020713d151748eec8f  loaded-20261111T210500/req/w054.ndjson
b843887b8b8a00f7047904561d1f1ac0b0751c998bbf7b4dd188beb3e92309e9  loaded-20261111T210500/req/w055.ndjson
dd2c0ddf3835059ce2863e16cfc62a044c0aeebccf6f898302cbb425ca9da452  loaded-20261111T210500/SHA256SUMS
43770774256fff90485dc5bdb60ddfab0f6a3b055f81ea014d0f44ae5d77068e  loaded-20261111T210500/show-modelfile.txt
dc4c92fc8530c7b9b81afc5c94f498c9388e3a211a1bc03ea4cef9248112b310  loaded-20261111T210500/show-parameters.txt
51b95450c33e6503d3a5c33d855a60757bc01f76a118524e68b66e5855d0b744  loaded-20261111T210500/state.txt
a6fe9ec6e26a38d99fca418b69826e0238b7a2bb319ff05eb153a6fcfd1fa28d  loaded-20261111T212811/api-ps-0-preload.json
a4886b06abd06dff747ab7a5b005ce409e23dec96ccedf6b1d5a0dccd911e0f5  loaded-20261111T212811/api-ps-1-loaded.json
1e7b48ea0ad3642481951354e4070cc0a2e986a230759e60197c7a2cdf2ef257  loaded-20261111T212811/api-ps-2-after-load.json
1abff1b8b3b953a07d54f47101231dced1f657772ba5d0706e1f29598554fd7e  loaded-20261111T212811/api-ps-3-after-idle.json
a6fe9ec6e26a38d99fca418b69826e0238b7a2bb319ff05eb153a6fcfd1fa28d  loaded-20261111T212811/api-ps-4-unloaded.json
a6fe9ec6e26a38d99fca418b69826e0238b7a2bb319ff05eb153a6fcfd1fa28d  loaded-20261111T212811/api-ps-5-end.json
8c53438cc74b8f861acd7543d2dc804b0ba7502009b3a6fd922034a683148e06  loaded-20261111T212811/api-show.json
c8297729d0e170945eb48ce13cf01ccfabcf29a6a3fd1a124cfe7c4b924bdd87  loaded-20261111T212811/api-tags.json
d08fbf1a7a1f1d21f83de452346b795b32ecd448b8ad5479144768bcedd23665  loaded-20261111T212811/api-version.json
3f7b82bf7f13e567eb24d062f250b524b11aa8aba308e6dbb9c68cfb529d6c56  loaded-20261111T212811/body.json
a75d58d1ba22902d0035f57c5b2a8229fa90ec9121e673902f3e396e3139affd  loaded-20261111T212811/compute-apps-0-preload.csv
ff3bdac0bdadd5d6e48bdbc0933393cc1f971badb25e8764f195eac722e0bd94  loaded-20261111T212811/compute-apps-1-loaded.csv
b1314b93d806319f2c966bbf62363f09803e007544528c4bf7aadcbe7d1da002  loaded-20261111T212811/compute-apps-2-after-load.csv
10a5be556e9da2053663bf03e24b7ddd16309a458fb6cc6a16aee36d0f9d20c3  loaded-20261111T212811/compute-apps-3-after-idle.csv
a75d58d1ba22902d0035f57c5b2a8229fa90ec9121e673902f3e396e3139affd  loaded-20261111T212811/compute-apps-4-unloaded.csv
a75d58d1ba22902d0035f57c5b2a8229fa90ec9121e673902f3e396e3139affd  loaded-20261111T212811/compute-apps-5-end.csv
628bfac68fe331b4d8ee88e0dce738cc91dbafd4892e589142ac7b73b4d9ae8e  loaded-20261111T212811/gpu.csv
2bcca4174c110fcb6a5aea2709d24f7d5329c9715f325bcf27d4af145f9c4f0d  loaded-20261111T212811/hardware.csv
624cfe65d38ab5166837a37921684c0638485b8b79a16e571f98e259c663537a  loaded-20261111T212811/host.csv
9a89deb7a19796bb7d3a96d5e054a15c78b5c106fad28d5c1991d039edb886e8  loaded-20261111T212811/identity.txt
0d4d26c6f7847ff59e525783b02501f137514e5205e7ad83a3b9494b88bde47b  loaded-20261111T212811/loaded-probe.sh
b54ef0f2db70cd3f7daefed366c812cf92eb626321e307c3e95ad0bfc8121f35  loaded-20261111T212811/nvidia-q.txt
8c69eb79c12eddaebda5eb3fe499f3e422790ab4174c8525d81321d757f8b9c0  loaded-20261111T212811/ollama-journal-run.txt
e2d74945a14a512f454a0a464d459bb1b6796f88027fcbeb32b377e30517b6ac  loaded-20261111T212811/ollama-journal-start.txt
5afa09229b3b77bf40e327b47400ebb2c2db2ccd95aed96f020f1b9e3c688143  loaded-20261111T212811/ollama-ps-0-preload.txt
5a6cf9abceeb953cd35d834d400894a70133e1118cece4efe8fe128abc33844e  loaded-20261111T212811/ollama-ps-1-loaded.txt
5a6cf9abceeb953cd35d834d400894a70133e1118cece4efe8fe128abc33844e  loaded-20261111T212811/ollama-ps-2-after-load.txt
5a6cf9abceeb953cd35d834d400894a70133e1118cece4efe8fe128abc33844e  loaded-20261111T212811/ollama-ps-3-after-idle.txt
5afa09229b3b77bf40e327b47400ebb2c2db2ccd95aed96f020f1b9e3c688143  loaded-20261111T212811/ollama-ps-4-unloaded.txt
5afa09229b3b77bf40e327b47400ebb2c2db2ccd95aed96f020f1b9e3c688143  loaded-20261111T212811/ollama-ps-5-end.txt
4c2b4408d02539926b9c304d2fb55f78ce31504fd9924ac0e3863d3d8bf9ac76  loaded-20261111T212811/ollama-version.txt
b2fc7ecae9812968a3c6411d79810c2b276b084399a540548b18c30ea3c7cf20  loaded-20261111T212811/phases.csv
7b64e96f0994cd4ac6bd6a0bb548b311d58467fd6b73a755888fb3c77a77e400  loaded-20261111T212811/pmon.txt
dfb14ffcb00e117f6a0ddd22ceccdeebbaec2f51f9cc91a9579bfb38f6e5978c  loaded-20261111T212811/req/after-idle-60s.ndjson
2f85c0f41572ba7a4131f276b672547f15eb5694e58cab2244b5dfdcc62965e4  loaded-20261111T212811/req/cold.ndjson
5cf87e69306873e1f72962922e012884cd2aad974cdb14865708919efc7a229e  loaded-20261111T212811/req/s01.ndjson
9048009ea8fc03474271acc659fbc31b3faefb4d456a05b5fc546da2feffeb14  loaded-20261111T212811/req/s02.ndjson
e2c1d4990fa63f5086a14474545383ab60e8a2bc92008b475fb818b51bac155d  loaded-20261111T212811/req/s03.ndjson
b67659d32fcef340f742cbe35f64fb082cb7909ce49545d66092cef9c04b3e4e  loaded-20261111T212811/req/s04.ndjson
07ec915dd67f91f8e3cec482117b0dc809380a6abc778b10e4a49cc60fbdffc7  loaded-20261111T212811/req/s05.ndjson
ca5e158763c509480589d47944099e97c3decfa938c78d93d3eef57b5fcb5456  loaded-20261111T212811/req/s06.ndjson
81052d1c9b8d39779951c6efbb7a65f142616aa88d045e351c2d6740e5883aac  loaded-20261111T212811/req/s07.ndjson
a9d1b8462189454e2d8a9635b1dbea488b688b38f156ad71ced873d939ab6b4c  loaded-20261111T212811/req/s08.ndjson
14ad875bcf921f644fcaaa1e474b55ef201f7ab9dc10b520c273483a9693c71d  loaded-20261111T212811/req/s09.ndjson
e3000e2668c51af96c90a98d63e8380c9c623616c5ea0bb1108e8d35a1d05b9d  loaded-20261111T212811/req/s10.ndjson
a21d14795b2180b35af28833cdf5625ba0a4023e8b15547ec1b67afe676a69d4  loaded-20261111T212811/req/s11.ndjson
eac08e461cd62aeddc4edadb298df188c699ca07ed45cd79db66700d090bafa2  loaded-20261111T212811/req/s12.ndjson
0f0237705bb7142024105d36a17b98a720a1a8212b57719df9ef492227a0ceb8  loaded-20261111T212811/req/s13.ndjson
a8382cec95c39f0226bb4d4a4eee6c89b5673cad3b959765b147225130244bd9  loaded-20261111T212811/req/s14.ndjson
b34f4032acf7adabeb5b079624e1c5f653e305f06bdfe5f97494ab8d50d48fa6  loaded-20261111T212811/req/s15.ndjson
bc9ab79016165655db41f157aa67c01440956fc173dca75563949eefd4d010d9  loaded-20261111T212811/req/s16.ndjson
96aba2ce1d8f3d3dbe2a7907a4e115df5e21c9fc23c96bad9efdeabfc13260f9  loaded-20261111T212811/req/s17.ndjson
62de8376e53af0de8cc049f3121445712265ac2ab744967cd41b21be87e30100  loaded-20261111T212811/req/s18.ndjson
f0120af1b5ac0ba34ef75332dc1329eaa7ac656173bb10533712e246be634cb6  loaded-20261111T212811/req/s19.ndjson
6f8cf457152aca35ab03368d66cb361b3a596820f928c7a85441034f3b32c92a  loaded-20261111T212811/req/s20.ndjson
626100a931065d4dce2d2e739d51c0d71f2d593c2e9c8b11a639add52a9ba4f2  loaded-20261111T212811/req/s21.ndjson
7e2b2ddafd1d21fdae4a2a5c26a734f42eb167be8da5e4d3d663147dff9508a1  loaded-20261111T212811/req/s22.ndjson
fcb6a0c16d0e30d832be198728a6828d79fd29f7e4be2607165b114498af2687  loaded-20261111T212811/req/s23.ndjson
825f187aff3abfb78fe311787c7a56f0c91ae9e46714646e8f2faf43ed331f1e  loaded-20261111T212811/req/s24.ndjson
c391289eb871e7ea36d100b56ddb649b342d57c9cb7bc5a5f4181aa1d79cd861  loaded-20261111T212811/req/s25.ndjson
6fc693f7125740d43a9ef7fbf872e569f2612f80baad4b7f4b77ec05f1484442  loaded-20261111T212811/req/s26.ndjson
94e7a175fe1fff9324e0a7ca07789db78fa9bc185ac5f79b38ac00bacac9c7ec  loaded-20261111T212811/req/s27.ndjson
e38993fb2f3b894854f8fe3f2fac461f987788d63260d1d16d13e14b448cd287  loaded-20261111T212811/req/s28.ndjson
f76bf5333b950fc5e7216363606352c6905204d4487a9bd6f0b59eb9e6bcb70f  loaded-20261111T212811/req/s29.ndjson
95e7e95e4469301cd389ef056dcfac5ae8318616d01967dff444c9d96dc3a538  loaded-20261111T212811/req/s30.ndjson
eb8c8491719e385eaf89fed2b01e1418785a801d8db247f125bef87c9008be7f  loaded-20261111T212811/req/s31.ndjson
04fc57b8b709dbfcb2b12abaef3cfb844cba8bc488aff5d30a03c21cb1b55bc4  loaded-20261111T212811/req/s32.ndjson
9088e0339e7877d28bdc8f6a912a468cd35a98f11aba7a15d0347cd501a18a39  loaded-20261111T212811/req/s33.ndjson
e37bd172920fd34656073055391e24a5fdf135c023486f4ae2b72ddf9e06b9f5  loaded-20261111T212811/req/s34.ndjson
810e68d2e0422ad3c7fe820e5ee2752fab5806f81aa31cd6587b7b0e612ac1d7  loaded-20261111T212811/req/s35.ndjson
2afaee5c4fb151cb45fe4da74616557c7c9c8b497617e6241cf1930f7ac1a697  loaded-20261111T212811/req/s36.ndjson
486effe6fed078f595acb8acfb4a037ea6c7552e7f43d5b48e645afd51613021  loaded-20261111T212811/requests.csv
e5f48298903246b467ef6de79ba1965d5d14d6f5ea29f63209fc17021a808cbc  loaded-20261111T212811/req/w001.ndjson
2a3ff863cdfb992516dd004123394824c3dfb95ea6dd97f3ca7a688cda72cfca  loaded-20261111T212811/req/w002.ndjson
a9efb258cb8bfd909f479006aa2785bac047ac3c12f276631539cb2ed9c6cc12  loaded-20261111T212811/req/w003.ndjson
fca0c063af9622e8ac6d404c3dadbd3b81ada064203ef0998bd4c54248deb306  loaded-20261111T212811/req/w004.ndjson
9ab413843e463007640db000116243405ee2191fae860a61ff9f630c8d795ca5  loaded-20261111T212811/req/w005.ndjson
b7d64b1cf5e485f3f2569861684cd3ccb5ea0435db7cb166fa76d3c4ecc75f1f  loaded-20261111T212811/req/w006.ndjson
242cffb6ec1b7d39fcada8251b8e81557d839968d2eb95ca8c5814d0813672f8  loaded-20261111T212811/req/w007.ndjson
d42521c64c5451c5b5dc87adf1f69278a8244f18214b2a15ecd3ce347f970a7e  loaded-20261111T212811/req/w008.ndjson
db5bb5c1d4215bd51220293e113f74410384c3ab52c73ebac626c0462d4c4ab5  loaded-20261111T212811/req/w009.ndjson
89b1e1030a38c7161e4dcb06ce1c7d7f7af695feaece16d12d25888d86a9e105  loaded-20261111T212811/req/w010.ndjson
8ee0c5e972c342dda596e9aa50510afa91075cd2dc13a2dfa31b8c68994bfec7  loaded-20261111T212811/req/w011.ndjson
4c8dceb08407fa96f2b7c5ec99a7e352698cf2402fbd8f084f5ee0b69c07691d  loaded-20261111T212811/req/w012.ndjson
5d3b1646c96eba91cc3546029972501b289a9b2c8afcdb2db9d0c30f45de7027  loaded-20261111T212811/req/w013.ndjson
5b23bd3f1411c1de50289d5ff607f32d016569986ec90269e9111b06b14f04a6  loaded-20261111T212811/req/w014.ndjson
6b1839adf160f3458bc7420c574262f2f321e6c34361b78b1e4458dc8883af6b  loaded-20261111T212811/req/w015.ndjson
f8a16b37aeb361e1abc1b3edafde32c344d06d27cfcc9fb70fb80cad0e2605f5  loaded-20261111T212811/req/w016.ndjson
94d42ff65f5be54a0f107b9173b93918ffc1991dd46c0053c5c2fd97be4827d6  loaded-20261111T212811/req/w017.ndjson
aa8467435a9edb524be2698c63688901c4ccf3c403f88d582a1305dc3d8784f6  loaded-20261111T212811/req/w018.ndjson
36aa3d470807f96c4e1fb4ccc3ecd0f8d8e1f551dda6a6b715c8bf236fc76bad  loaded-20261111T212811/req/w019.ndjson
2b766da2fb91c73d56878e3a96eaf05d606bc99cb2ec8c76f3795b5c2198b4f9  loaded-20261111T212811/req/w020.ndjson
b7249ff4b80e92aab23fe9cd39ea28578c190b03da1db942bf0515546b4d04e9  loaded-20261111T212811/req/w021.ndjson
8d1704b2e1a0761a5b27da01a45e1c10350177b441248074a0d2a5bddb032d51  loaded-20261111T212811/req/w022.ndjson
87d5d6c8413ba52ed32083e896f0a3b51c94efe68bcaf282d3639510cec3f126  loaded-20261111T212811/req/w023.ndjson
f4ed45f59ae02841aa1b6cf6e897b63913db827647a324bc3d73a43a10afec09  loaded-20261111T212811/req/w024.ndjson
f6ba34197ef493441a7cc680a2c030eb61f4c130ed1c0c380ae934615e45d573  loaded-20261111T212811/req/w025.ndjson
8eec7668d8f8967712fd5cf472af82258c4b0e9ef965b36eaa61c21a5dced947  loaded-20261111T212811/req/w026.ndjson
9e91753f2d21c913d3093980dcb2225a2d31c02bf4b11e128b17a52fa8e82bf2  loaded-20261111T212811/req/w027.ndjson
492fb5f55a96f658e983e80fff18c6dfb3ea57bc6a3053a292e9af828e87684b  loaded-20261111T212811/req/w028.ndjson
aefac5926fa05c0d2fc069bbca6b794ea38c4a1740a74ac765776b3d81d697a3  loaded-20261111T212811/req/w029.ndjson
b5788ea689f7eb211d1a25937f73fbedd239bd6f8f36e9823964ec66ff210175  loaded-20261111T212811/req/w030.ndjson
c4e1400a1ce95f1cd15504e17475f884bfcdc0ce46218f2107906c8f695bd10d  loaded-20261111T212811/req/w031.ndjson
443fd1a8a67ceb8970cccab7283aed468fed51517b42c3aa759249f60f3ca079  loaded-20261111T212811/req/w032.ndjson
8dac05bb91fbb7eff89dab31d04a179f2748b254382c968a5613da385d341e18  loaded-20261111T212811/req/w033.ndjson
8f1c287eb0e6d619458a956f1c735f2f97a3a029f8269ab82f80fdbc22f061a4  loaded-20261111T212811/req/w034.ndjson
15d5ce233638da638f6ed28c400c87989e409d20d4baa78973ee401d997dd8c5  loaded-20261111T212811/req/w035.ndjson
0b0de26700ef1ab536b0e6c0960bc07f3d6c883ec362a66306dec9ff453811b2  loaded-20261111T212811/req/w036.ndjson
4da51751b8683e2cdd9721826f4b6d539f28d3a75a0be45a5ba3c227cd499550  loaded-20261111T212811/req/w037.ndjson
1882e1bd2a24be691aed5bb41dc65bfce3e37f1dfc992a3b861f43d4e9d73801  loaded-20261111T212811/req/w038.ndjson
ca6ab1421b87ae7be845a2fed19306240b360936304ec351cf35a00769f73e14  loaded-20261111T212811/req/w039.ndjson
57f536827f0c4badcfae298dd54ccbf3ed0843a895f983b33b09c182ab474c24  loaded-20261111T212811/req/w040.ndjson
cd7ef570b2bbf440e2291c5b5894b94fc8da0bfc17c9fb782b9fb92f7f1903ef  loaded-20261111T212811/req/w041.ndjson
e6f426622679aa82a6f6e09b3fc63c8467ea58ab6febb30c4946b850630cf34c  loaded-20261111T212811/req/w042.ndjson
f94cf5d0bd71f2b9bd5098dd86d3e3d3ddd46d6a240b1579702a4c3f788a850e  loaded-20261111T212811/req/w043.ndjson
a6e8a551b89bf261d002a45d9ddebc24baad2fdd636292858b799b914088c389  loaded-20261111T212811/req/w044.ndjson
a91b275c33453ec96243813e1985e41cbc4c1916390b9a078f0b652042629dd9  loaded-20261111T212811/req/w045.ndjson
334f5754cd46a653eefd0bd8d0822dac33e56eebe85b13e76841cdea7a6ad3d8  loaded-20261111T212811/req/w046.ndjson
ac7bfbf77611772ad63b86d3a3c7030e32e0065828000dd25b3cc35161321210  loaded-20261111T212811/req/w047.ndjson
9d89a69253f128603152092318a2dceaa0cb727098a8746947fcd3a0617cd72f  loaded-20261111T212811/req/w048.ndjson
cd06887991868fa6dadedbf7cba82d4346a79bee48f74c91d73a55dacbafdee1  loaded-20261111T212811/req/w049.ndjson
25320740a4275203f12c0032005da44fafa4416e7328394fbc26dbac8983c935  loaded-20261111T212811/req/w050.ndjson
ee59fca704b1a7e59224cdf405b8c7bdf43ad4e7d03113792ed01e9aa4eb4310  loaded-20261111T212811/req/w051.ndjson
1a634f5a4711907a603206205639a82dd53fd9a6ea7f9f90f99c3d17f70c1bca  loaded-20261111T212811/req/w052.ndjson
568b5d5a8521de89014929a19202ac37506bdabe7f1a6441da3fc5c744fad205  loaded-20261111T212811/req/w053.ndjson
6e87f9bd58f2a5470c42f0f2e009ebc45ebba57bf71c73099d1b87892b5c4bb2  loaded-20261111T212811/req/w054.ndjson
af630f65a20f473daf88010a6df09510044987da97b2f3357ba027217b4ee7f7  loaded-20261111T212811/SHA256SUMS
43770774256fff90485dc5bdb60ddfab0f6a3b055f81ea014d0f44ae5d77068e  loaded-20261111T212811/show-modelfile.txt
dc4c92fc8530c7b9b81afc5c94f498c9388e3a211a1bc03ea4cef9248112b310  loaded-20261111T212811/show-parameters.txt
b9cb7bb32f21095fd4ca184dea95a7399f155aa200442e2da32ffa3d9268d834  loaded-20261111T212811/state.txt
0d4d26c6f7847ff59e525783b02501f137514e5205e7ad83a3b9494b88bde47b  loaded-probe.sh
b5f805c949c1119efa7c51278cdd34d9e0a62dbb04e2a9e00cd0fe6c73379cd5  nvidia-q.txt
e27455490c6c260d8ca6bd361689517e25fc189306066b65603420e6f5f08f08  platform-profile-choices.txt
bb79b2c53870a8c7049c8890d51a5a66574f6344cc6b2ca6b30d9b76e39116ad  platform-profile.txt
82e4dbe76a1c3eac500637965138b6b26d7950e4886143d29913f7cc18343d04  power-profile.txt
de7844140abbe93826c9967550ef88b29f84a4c4b16f00c4354988799dbc3175  vram-idle-20261111T1812.csv
ffa5994bb133042663a4330b1bda32c61940984445ee6dee2d607b251f8b0f83  vram-idle-20261111T1837.csv
5eb851490211ad91b734e4e843b8fd9efad48b592060c1682e54e9ec9db510ef  vram-idle-20261111T1838.csv
```
