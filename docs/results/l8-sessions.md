# L8 session record

Status: RECORD ONLY. Per-run fields as written by the runner; no cross-session analysis here. The
five counted sessions are complete; the L8 verdict is in `docs/results/l8-result.md`. Kept under pre-registration §7, "Evidence to retain with every number"
(`docs/results/perf-gate-preregistration.md:725`): the git-ignored raw folders under
`scratchpad/run9/l8-runs/` are not durable evidence on their own, so each folder has a retained owner
copy and a SHA-256 manifest, and only safe summaries and hashes are published here.

## Evidence

- Owner copy: `~/ledger-evidence/l8/<folder>/` (outside the repository), made with `cp -a`. Every file
  in each copy was hashed and matched its original before the manifest was written.
- Manifest: `docs/results/evidence/l8/<folder>.sha256`, a sorted `sha256sum` listing with paths
  relative to the folder. It is byte-identical to `~/ledger-evidence/l8/<folder>.sha256`.
- Check a copy with: `cd ~/ledger-evidence/l8/<folder> && sha256sum -c <repo>/docs/results/evidence/l8/<folder>.sha256`.

## Columns

Every value is copied from the run's own `run-N.json` or `session.json`, without rounding.
UNVERIFIED means the runner did not write the field.

- **Started**: `meta.started_utc`, as written. The runner writes these values with a `+05:30`
  offset; the folder name carries the session start in UTC (`...Z`).
- **Rebooted**: `session.json` `rebooted`.
- **Kernel**: `meta.conditions.parsed.kernel_release`.
- **Reg. commit / contract**: `registration_commit`; first 12 hex digits of `contract_sha256`.
- **Start GPU C**: `evidence.gpu[0].temperature_c`, the sample the runner's start guard checks
  (`src/ledger/perf_gate.py:533`).
- **Max GPU C**: the runner writes no per-run maximum field, so every cell is UNVERIFIED. The
  per-sample series is inside `run-N.json` and is covered by the manifest.
- **Temp guard**: `analysis.guard_results.checks.temperature`.
- **Inter-run cool-down**: the `intercool` block (`waited_s`, `timed_out`, first and last
  `[seconds, C]` entries of `series`, `target_c`). Only the folders from `L8-session1-20261126T082823371675Z` on have it.
- **Start-bound wait s**: `meta.waits.cooldown.seconds`.
- **Rate**: `summary.run_median_rate`, the run's own summary rate. It is `null` when the run is not valid.
- **Valid / reasons**: `summary.valid` and `summary.reasons`, written by `l8_run_summary`
  (`src/ledger/perf_experiments.py:129-147`). A run is valid only when `infra` is empty, the core
  reasons are exactly `["contract_unbound"]`, and there are three float attempt rates.
  `contract_unbound` is expected in L8, which runs the unbound contract (`src/ledger/perf_runners.py:537-538`).

## Runs

| Folder | Run | Started | Rebooted | Kernel | Reg. commit | Contract | Start GPU C | Max GPU C | Temp guard | Inter-run cool-down | Start-bound wait s | Rate | Valid | Reasons |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `L8-session1-20261121T204421943084Z` | — | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | no `run-N.json` written by the runner (folder holds only `run-1.journal.jsonl`); reason UNVERIFIED |
| `L8-session1-20261121T205038857830Z` | 1 | `2026-11-22T02:20:48.867045+05:30` | `true` | UNVERIFIED | `192c251` | `91d4a05cee9b` | UNVERIFIED | UNVERIFIED | UNVERIFIED | no `intercool` field (UNVERIFIED) | UNVERIFIED | `summary.run_median_rate` `null` | `false` | `model_export_changed`, `invalid_evidence` |
| `L8-session1-20261121T205038857830Z` | 2 | `2026-11-22T02:20:50.006033+05:30` | `true` | UNVERIFIED | `192c251` | `91d4a05cee9b` | UNVERIFIED | UNVERIFIED | UNVERIFIED | no `intercool` field (UNVERIFIED) | UNVERIFIED | `summary.run_median_rate` `null` | `false` | `model_export_changed`, `invalid_evidence` |
| `L8-session1-20261121T211418495429Z` | — | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | no `run-N.json` written by the runner (folder holds only `run-1.journal.jsonl`); reason UNVERIFIED |
| `L8-session1-20261121T211451049443Z` | 1 | `2026-11-22T02:45:03.369858+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `3d455a0accda` | `41` | UNVERIFIED | failed: `gpu_start_temperature_high` | no `intercool` field (UNVERIFIED) | `1.0001905039998746` | `summary.run_median_rate` `null` | `false` | `contract_unbound`, `hardware_changed`, `gpu_start_temperature_high` |
| `L8-session1-20261121T211451049443Z` | 2 | `2026-11-22T02:52:02.593936+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `3d455a0accda` | `42` | UNVERIFIED | failed: `gpu_start_temperature_high` | no `intercool` field (UNVERIFIED) | `90.04981495300012` | `summary.run_median_rate` `null` | `false` | `contract_unbound`, `hardware_changed`, `gpu_start_temperature_high` |
| `L8-session1-20261122T110725541774Z` | 1 | `2026-11-22T16:37:25.652483+05:30` | `true` | UNVERIFIED | `192c251` | `3d455a0accda` | UNVERIFIED | UNVERIFIED | UNVERIFIED | no `intercool` field (UNVERIFIED) | UNVERIFIED | `summary.run_median_rate` `null` | `false` | `model_export_changed`, `invalid_evidence` |
| `L8-session1-20261122T110725541774Z` | 2 | `2026-11-22T16:37:26.784209+05:30` | `true` | UNVERIFIED | `192c251` | `3d455a0accda` | UNVERIFIED | UNVERIFIED | UNVERIFIED | no `intercool` field (UNVERIFIED) | UNVERIFIED | `summary.run_median_rate` `null` | `false` | `model_export_changed`, `invalid_evidence` |
| `L8-session1-20261126T071047995802Z` | 1 | `2026-11-26T12:40:48.104684+05:30` | `true` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `37` | UNVERIFIED | passed | no `intercool` field (UNVERIFIED) | `8.385999990423443e-06` | `summary.run_median_rate` `62.29158683360024` | `true` | `contract_unbound` |
| `L8-session1-20261126T071047995802Z` | 2 | `2026-11-26T12:47:45.407605+05:30` | `true` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `42` | UNVERIFIED | failed: `gpu_start_temperature_high` | no `intercool` field (UNVERIFIED) | `88.04866588499999` | `summary.run_median_rate` `null` | `false` | `contract_unbound`, `gpu_start_temperature_high` |
| `L8-session1-20261126T082823371675Z` | 1 | `2026-11-26T13:59:23.887023+05:30` | `true` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `36` | UNVERIFIED | passed | `intercool.waited_s` `60.37199346` (`timed_out` `false`; series first `[0.0, 38]` → last `[60.372, 35]`, `target_c` `38`) | `1.0118999966834963e-05` | `summary.run_median_rate` `62.355521447435976` | `true` | `contract_unbound` |
| `L8-session1-20261126T082823371675Z` | 2 | `2026-11-26T14:10:52.786844+05:30` | `true` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `38` | UNVERIFIED | passed | `intercool.waited_s` `271.64276916000006` (`timed_out` `false`; series first `[0.0, 52]` → last `[271.643, 38]`, `target_c` `38`) | `6.091000159358373e-06` | `summary.run_median_rate` `62.33917811178981` | `true` | `contract_unbound` |
| `L8-session2-20261126T153321561999Z` | 1 | `2026-11-26T21:04:22.059208+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `36` | UNVERIFIED | passed | `intercool.waited_s` `60.37018350899962` (`timed_out` `false`; series first `[0.0, 36]` → last `[60.37, 35]`, `target_c` `38`) | `8.816001354716718e-06` | `summary.run_median_rate` `62.308066959097744` | `true` | `contract_unbound` |
| `L8-session2-20261126T153321561999Z` | 2 | `2026-11-26T21:15:10.834682+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `38` | UNVERIFIED | passed | `intercool.waited_s` `231.41901484000118` (`timed_out` `false`; series first `[0.0, 50]` → last `[231.419, 38]`, `target_c` `38`) | `2.5197001377819106e-05` | `summary.run_median_rate` `62.25659148337699` | `true` | `contract_unbound` |
| `L8-session3-20261127T133246486257Z` | 1 | `2026-11-27T19:03:47.000830+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `36` | UNVERIFIED | passed | `intercool.waited_s` `60.36601540699985` (`timed_out` `false`; series first `[0.0, 38]` → last `[60.366, 36]`, `target_c` `38`) | `9.318000138591742e-06` | `summary.run_median_rate` `62.32161474433693` | `true` | `contract_unbound` |
| `L8-session3-20261127T133246486257Z` | 2 | `2026-11-27T19:16:22.418216+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `38` | UNVERIFIED | passed | `intercool.waited_s` `337.06440199300005` (`timed_out` `false`; series first `[0.0, 51]` → last `[337.064, 38]`, `target_c` `38`) | `6.933000804565381e-06` | `summary.run_median_rate` `62.27725688561532` | `true` | `contract_unbound` |
| `L8-session5-20261128T091027900140Z` | 1 | `2026-11-28T14:41:28.413667+05:30` | `true` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `36` | UNVERIFIED | passed | `intercool.waited_s` `60.359858539000015` (`timed_out` `false`; series first `[0.0, 36]` → last `[60.36, 35]`, `target_c` `38`) | `9.186999932353501e-06` | `summary.run_median_rate` `62.217613268834405` | `true` | `contract_unbound` |
| `L8-session5-20261128T091027900140Z` | 2 | `2026-11-28T14:53:23.668723+05:30` | `true` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `38` | UNVERIFIED | passed | `intercool.waited_s` `296.80598562599994` (`timed_out` `false`; series first `[0.0, 52]` → last `[296.806, 38]`, `target_c` `38`) | `7.073999995554914e-06` | `summary.run_median_rate` `62.21665440123141` | `true` | `contract_unbound` |
| `L8-session4-20261128T134305170500Z` | 1 | `2026-11-28T19:14:05.662353+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `35` | UNVERIFIED | passed | `intercool.waited_s` `60.37260649899872` (`timed_out` `false`; series first `[0.0, 38]` → last `[60.373, 35]`, `target_c` `38`) | `8.4550010797102e-06` | `summary.run_median_rate` `62.40755013729865` | `true` | `contract_unbound` |
| `L8-session4-20261128T134305170500Z` | 2 | `2026-11-28T19:24:27.270024+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `38` | UNVERIFIED | passed | `intercool.waited_s` `206.2602090399996` (`timed_out` `false`; series first `[0.0, 51]` → last `[206.26, 38]`, `target_c` `38`) | `8.225000783568248e-06` | `summary.run_median_rate` `62.39254890435022` | `true` | `contract_unbound` |

## Excluded sessions

Sessions the owner excluded from the L8 count although the runner marked their runs valid. The run
rows are moved here from the Runs table unchanged, with their rates still shown, and are not used in
any L8 statistic. Attempts the runner itself marked invalid stay in the Runs table above with the
runner's reasons. The owner's decision for each session is on its line under Sessions.

| Folder | Run | Started | Rebooted | Kernel | Reg. commit | Contract | Start GPU C | Max GPU C | Temp guard | Inter-run cool-down | Start-bound wait s | Rate | Valid | Reasons |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `L8-session4-20261127T184003088731Z` | 1 | `2026-11-28T00:11:03.584951+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `36` | UNVERIFIED | passed | `intercool.waited_s` `60.37243073099671` (`timed_out` `false`; series first `[0.0, 38]` → last `[60.372, 35]`, `target_c` `38`) | `8.566003089072183e-06` | `summary.run_median_rate` `62.32643112070741` | `true` | `contract_unbound` |
| `L8-session4-20261127T184003088731Z` | 2 | `2026-11-28T00:22:27.610608+05:30` | `false` | `7.0.0-43-generic` | `192c251` | `633fc17bc427` | `38` | UNVERIFIED | passed | `intercool.waited_s` `266.637412013999` (`timed_out` `false`; series first `[0.0, 52]` → last `[266.637, 38]`, `target_c` `38`) | `8.356000762432814e-06` | `summary.run_median_rate` `62.31565885520942` | `true` | `contract_unbound` |

## Sessions

A session counts toward L8 only when both of its runs have `summary.valid` `true` and the owner has
not excluded it (see Excluded sessions). The runner exits 0 only when both runs are valid
(`src/ledger/perf_runners.py:548`); it does not see owner exclusions. L8 requires all ten runs to be
valid (`docs/results/perf-gate-preregistration.md:572-598`).

- `L8-session1-20261121T204421943084Z`: **counts toward L8: no.** The runner wrote no `session.json` or `run-N.json`, so it recorded no validity decision or reason (UNVERIFIED).
- `L8-session1-20261121T205038857830Z` (`session.json` `session` 1, `rebooted` `true`): **counts toward L8: no.** `summary.valid` is not `true` for run 1 (`model_export_changed`, `invalid_evidence`); run 2 (`model_export_changed`, `invalid_evidence`).
- `L8-session1-20261121T211418495429Z`: **counts toward L8: no.** The runner wrote no `session.json` or `run-N.json`, so it recorded no validity decision or reason (UNVERIFIED).
- `L8-session1-20261121T211451049443Z` (`session.json` `session` 1, `rebooted` `false`): **counts toward L8: no.** `summary.valid` is not `true` for run 1 (`contract_unbound`, `hardware_changed`, `gpu_start_temperature_high`); run 2 (`contract_unbound`, `hardware_changed`, `gpu_start_temperature_high`).
- `L8-session1-20261122T110725541774Z` (`session.json` `session` 1, `rebooted` `true`): **counts toward L8: no.** `summary.valid` is not `true` for run 1 (`model_export_changed`, `invalid_evidence`); run 2 (`model_export_changed`, `invalid_evidence`).
- `L8-session1-20261126T071047995802Z` (`session.json` `session` 1, `rebooted` `true`): **counts toward L8: no.** `summary.valid` is not `true` for run 2 (`contract_unbound`, `gpu_start_temperature_high`).
- `L8-session1-20261126T082823371675Z` (`session.json` `session` 1, `rebooted` `true`): **counts toward L8: yes.** Both runs have `summary.valid` `true`.
- `L8-session2-20261126T153321561999Z` (`session.json` `session` 2, `rebooted` `false`): **counts toward L8: yes.** Both runs have `summary.valid` `true`.
- `L8-session3-20261127T133246486257Z` (`session.json` `session` 3, `rebooted` `false`): **counts toward L8: yes.** Both runs have `summary.valid` `true`.
- `L8-session4-20261127T184003088731Z` (`session.json` `session` 4, `rebooted` `false`): **counts toward L8: no (excluded by owner decision).** Both runs have `summary.valid` `true`; the exclusion comes from the owner decision below, not from the runner. Its run rows are under Excluded sessions.
  **Owner decision** (verbatim, dated 2026-11-28): "Session 4 (L8-session4-20261127T184003088731Z) is EXCLUDED from the L8 count. Reason: a Claude Code terminal was open during measurement, breaching the pre-registered 'close optional apps before measuring' rule (docs/results/perf-gate-preregistration.md:577-578) and checklist item 1 (src/ledger/perf_preflight.py:34-35). The decision was made before looking at session 4's rates or its effect on session spread."
  **Owner disclosure** (stated by the owner on 2026-11-28; not a runner field): "An idle Claude Code terminal was open during this session although checklist item 1 was answered yes; the runner's own preflight passed."

- `L8-session5-20261128T091027900140Z` (`session.json` `session` 5, `rebooted` `true`): **counts toward L8: yes.** Both runs have `summary.valid` `true`.
- `L8-session4-20261128T134305170500Z` (`session.json` `session` 4, `rebooted` `false`): **counts toward L8: yes.** Both runs have `summary.valid` `true`. This is the replacement for the excluded `L8-session4-20261127T184003088731Z`. It keeps label 4 and ran after session 5; it started 4 h 08 min after session 5 ended (`2026-11-28T15:04:29.032276+05:30` → `2026-11-28T19:13:05.237047+05:30`). Order by start time is Amendment 8 §4.2.

Sessions counting toward L8: **5 of 5** (`L8-session1-20261126T082823371675Z`, `L8-session2-20261126T153321561999Z`, `L8-session3-20261127T133246486257Z`, `L8-session5-20261128T091027900140Z`, `L8-session4-20261128T134305170500Z`, in start-time order). The L8 verdict is in `docs/results/l8-result.md`.
