# Amendment 8: reboot evidence from the boot log, sessions in time order, boot time recorded on Linux

Status: **PROPOSED (drafted 2026-11-28 by the agent on the owner's two decisions of 2026-11-28; owner approval
pending).** Text only. Code is built only after the replacement L8 session (below), so every counted L8 run stays
on manifest v3c (`c3afdfbf…`). No threshold, rate, target or kill value changes. **L8: NOT MEASURED**: the
aggregate has not produced a verdict (its one run, 2026-11-28 15:06 IST, returned INCOMPLETE for the defect in §1
and printed no L8 statistic).

## 1. Defect

`schedule_check` (`src/ledger/perf_experiments.py:86-111`) checks each session's reboot declaration against
`boot_time` changes between consecutive sessions (`:105-108`). On Linux the runner never fills `boot_time`: only the
Windows conditions script captured it (`src/ledger/perf_telemetry.py:256, 283`); the real `Session` sets none
(`src/ledger/perf_runners.py:286-298` fills it for fake sessions only). All five L8 `session.json` files carry
`"boot_time": null`. `None == None`, so every session reads as "no reboot", and any session declared `rebooted`
after the first is flagged. L10 uses the same check and would hit the same defect.

Second issue, same function: sessions are ordered by their `session` label (`:89`), and the labels must be exactly
1–5 (`:90-91`). The owner excluded session 4 (below), so its replacement is labelled 4 but runs after session 5;
ordered by label, the 4 h gap check would compare it in the wrong order.

## 2. Owner decisions (2026-11-28, chat)

1. **Session 4 is excluded** (`L8-session4-20261127T184003088731Z`): an idle Claude Code terminal was open while
   checklist item 1 was answered yes. Recorded in `docs/results/l8-sessions.md` (#58). One replacement session runs
   on v3c, labelled 4, no earlier than 4 h after session 5 ended (2026-11-28 15:04:29 IST), not after a reboot.
2. **"Rebooted" is taken from the boot log**, the code's meaning: *the machine booted since the previous counted
   session*. The owner's declarations are kept beside it; a mismatch is disclosed, not hidden.

## 3. Evidence

Captured by the owner 2026-11-28 15:13 IST, before this text (`scratchpad/run9/`, owner copy; hashes):

- `boot-evidence-20261128.txt` sha256 `a8ff0d25acfaf35991884a2213b42dc84f779b6a78d77bbb48d22f1eb48df3ac`
  (`date`, `uptime -s`, `timedatectl`, `journalctl --list-boots`)
- `boot-evidence-20261128.json` sha256 `95b115b497e26fdaa6938882b6651bc76fb4bbe930d67df67352e5921f6ddf21`
  (`journalctl --list-boots -o json`)

The hardware clock runs in local time (dual boot; `timedatectl` warns), so each boot's **first** journal entry is
stamped about 5 h 30 min ahead until the clock syncs; **last** entries are correct (current boot: first entry
19:50:38, `uptime -s` 14:20:36). The rule below therefore uses last entries only: a session belongs to the boot whose
last entry is the first one at or after the session's start, after the previous boot's last entry.

| Session (start, IST) | Boot (journal index) | Booted since previous counted session | Declared | Agree |
|---|---|---|---|---|
| 1 (2026-11-26 13:58) | −6 (previous boot's last entry 13:49:57) | yes (first counted session; boot about 8 min before) | yes | yes |
| 2 (2026-11-26 21:03) | −6 | no | no | yes |
| 3 (2026-11-27 19:02) | −4 (previous boot's last entry 18:02:58) | **yes** | **no** | **no: disclosed** |
| 5 (2026-11-28 14:40) | 0 (previous boot's last entry 14:20:16) | yes | yes | yes |
| 4 replacement (≥ 2026-11-28 19:05) | to be read after the session | expected no | no | to check |

Session 3: the owner rebooted at about 18:03 for a first attempt, which timed out on the 38 C pre-start wait; the
counted session started about an hour later. "Right after a reboot" was honestly answered no; by the code's
meaning it is a reboot session. Counts by the log, with the replacement as expected: after a reboot 3 (1, 3, 5),
without 2 (2, 4) — both ≥ 2 (prereg:572-576).

## 4. Change (built after the replacement session)

1. **Boot evidence input.** `l8.py aggregate --boot-evidence FILE`: a JSON written by a small owner-run script from
   `journalctl --list-boots -o json`, mapping each counted session folder to its boot id by the last-entry rule
   above. `schedule_check` compares boot ids between consecutive counted sessions instead of `boot_time`. Declared
   flags are reported beside the evidence; a mismatch is a listed disclosure, not a failure. Without the flag the old
   behaviour is unchanged.
2. **Counted set and time order.** `--sessions FOLDER…` names the counted folders explicitly (the owner's
   selection, recorded); `schedule_check` orders them by `started_utc`. The 1–5 label check stays.
3. **Boot time on Linux from now on.** The real `Session` records `boot_time` from `/proc/stat` `btime` and the
   boot id from `/proc/sys/kernel/random/boot_id`, so L10 needs no journal evidence. Fake sessions are unchanged.
4. Tests with fakes for each: the last-entry rule (including the 5 h 30 min first-entry skew), a mismatch reported
   as a disclosure, time ordering with a later-run lower label, and btime capture.

Built together with Amendment 7 into `perf-gate-build`; one new manifest (v3d), captured before L9/L10. The L8
aggregate runs on v3d code over v3c session files (the contract is unchanged; manifest identity is recorded).

## 5. Not changed

The 4 h gap, ≥ 3 calendar days, ≥ 2 sessions after a reboot and ≥ 2 without, the CV target and kill, B's
definition, every run's validity rules, and all session files (no raw file is edited).
