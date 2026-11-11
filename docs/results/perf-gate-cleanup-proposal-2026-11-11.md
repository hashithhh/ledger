# Perf gate cleanup proposal - 2026-11-11

Status: **PROPOSAL for owner decision.** Written against `07d59ae` on
`perf-gate-build`. Nothing in this document has been applied: no code, test,
registered value, decision logic or git history was changed, and no measurement,
sampler, Ollama call or hardware command was run. **L8/L9/L10: NOT MEASURED.**

## 1. The problem, as verified

- The approved text registers a pre-load VRAM envelope of **400-900 MiB**:
  `docs/results/perf-gate-preregistration.md:321`, `:342`, `:61`, and
  `docs/adr/022-performance-gate.md:52`, `:209`. Approved text is `5892565`,
  approval record `852e000` (`perf-gate-preregistration.md:3`).
- The code default is **100**: `src/ledger/perf_contract.py:98`. It was 400 from
  the file's creation in `f2b3d3d` until `07d59ae` changed it. That commit's
  only other change to the file is the module docstring
  (`perf_contract.py:3-6`).
- Amendment 4 is **PROPOSED** and says so itself
  (`docs/results/perf-gate-amendment-4.md:3-5`, `:11-12`, `:136-137`).
- The contract still stamps `registration_commit = "5892565"`
  (`perf_contract.py:151`), and that value flows into the runner manifest
  (`perf_manifest.py:100`). A contract built today therefore claims the
  approved registration while carrying an unapproved guard.
- Nothing in code checks the contract's approval status. The only status gate
  is the closed-app deny list (`perf_preflight.py:134-137`). `l8_contract`
  builds from `PerfContract()` defaults (`perf_runners.py:722`), so a real L8
  contract would inherit 100 without any refusal.
- Two user-facing strings are now false: the `GuardParameters` docstring
  "Registered bounds, copied from pre-registration section 4"
  (`perf_contract.py:93`) and the preflight message "outside the registered
  100-900 MiB (§4 Pre-load VRAM)" (`perf_preflight.py:321-322`). Section 4
  registers 400-900.
- `07d59ae` is already on `origin/perf-gate-build` according to the local
  remote-tracking ref. Splitting it means rewriting pushed history.

Every other default in `GuardParameters` and `PerfContract` matches the
approved text (appendix).

## 2. Option A - revert the default to 400, keep Amendment 4 as a doc

End state: `perf_contract.py` and the four perf test files are back at their
`b4194b0` content; `docs/results/perf-gate-amendment-4.md` stays as a PROPOSED
record; the unapproved implementation is parked on its own branch so approval
later is one checkout.

### Tests that change

Reverting only the default, leaving the tests as they are, gives
**18 failed / 225 passed** in the four files (run in a throwaway copy):

| File | Failing tests under 400 |
|---|---|
| `tests/test_perf_contract.py` | `test_amendment_4_floor_changes_identity_without_rewriting_old_snapshots` |
| `tests/test_perf_rehearsal.py` | `test_amendment_4_closed_app_vram_reaches_the_whole_protocol_with_fakes[100]`, `[156]`, `[275]` |
| `tests/test_perf_gate.py` | `test_guard_boundaries_are_inclusive[100]`; `test_amendment_4_preload_guard_in_summary_and_full_idle_trace[summary-156]`, `[summary-275]`, `[idle_trace-156]`, `[idle_trace-275]` |
| `tests/test_perf_preflight.py` | `test_registered_bounds_pass_at_equality`; `test_preload_vram_outside_the_registered_envelope_fails[0]`, `[99]`, `[901]`, `[None]`; `test_amendment_4_admits_closed_app_idle_samples[156]`, `[209]`, `[249]`, `[275]` |

So the tests go back with the code. Restoring all four files to `b4194b0`
gives **222 passed** (was 243 at HEAD). The 21-test difference:

- Removed (added by `07d59ae`): the contract identity test (1), the rehearsal
  whole-protocol test (4), the gate summary/idle-trace test (8),
  `test_amendment_4_admits_closed_app_idle_samples` (5),
  `test_old_preload_bounds_remain_effective_when_explicitly_pinned` (1).
- Restored to the approved bound:
  `test_preload_failure_outranks_both_postload_changes` (99 back to 399),
  `test_guard_boundaries_are_inclusive` (two cases back to one at 400),
  `test_registered_bounds_pass_at_equality` (100 back to 400),
  `test_preload_vram_outside_the_registered_envelope_fails` (four cases back to
  three, message back to "400-900 MiB").

### Route A1 - additive, no history rewrite (recommended route)

```bash
git switch perf-gate-build
git status --short        # expect only this proposal file, untracked

# keep the unapproved implementation recoverable
git branch perf-gate-amendment-4-proposed 07d59ae

# put the contract and its tests back to the approved state
git checkout b4194b0 -- src/ledger/perf_contract.py \
  tests/test_perf_contract.py tests/test_perf_gate.py \
  tests/test_perf_preflight.py tests/test_perf_rehearsal.py
git status --short        # expect five staged files (M) plus this proposal

.venv/bin/python -m pytest -q -m "not slow" tests/test_perf_contract.py \
  tests/test_perf_rehearsal.py tests/test_perf_gate.py tests/test_perf_preflight.py
                          # expect 222 passed

git commit -m "revert(perf): restore approved 400 MiB pre-load floor; Amendment 4 stays PROPOSED doc-only"
git push origin perf-gate-build
git push -u origin perf-gate-amendment-4-proposed   # optional
```

### Route A2 - literally split the WIP commit (rewrites pushed history)

```bash
git switch perf-gate-build
git branch backup/wip-07d59ae 07d59ae       # safety ref
git reset --soft b4194b0
git restore --staged .

git add docs/results/perf-gate-amendment-4.md
git commit -m "docs(perf): Amendment 4 PROPOSED - closed-app pre-load VRAM floor (doc only, not approved)"

git add "Claude outputs/ledger-run4-claude-code-prompt.md"   # or leave it out
git commit -m "chore: keep Run 4 Claude Code prompt"

git switch -c perf-gate-amendment-4-proposed
git add src/ledger/perf_contract.py tests/test_perf_contract.py \
  tests/test_perf_gate.py tests/test_perf_preflight.py tests/test_perf_rehearsal.py
git commit -m "PROPOSED (not approved): Amendment 4 implementation - 100 MiB pre-load floor and tests"

git switch perf-gate-build
git status --short        # expect only this proposal file, untracked
git push --force-with-lease=perf-gate-build:07d59ae origin perf-gate-build
git push -u origin perf-gate-amendment-4-proposed
```

Both routes were dry-run in throwaway clones outside the repository, without
the pushes. Each ended with `preload_memory_min_mib: int = 400`, the amendment
document still tracked, and 222 passed. In A2 the parked branch's tree was
identical to `07d59ae`.

## 3. Option B - keep 100, mark contract and manifest UNAPPROVED

There is no place to put that mark today. `PerfContract` has no status field,
`from_snapshot` refuses any unknown or missing field (`perf_contract.py:270`),
and `verify_manifest` refuses unknown keys (`perf_manifest.py:135`). B is
therefore one of two things:

- **B1, comments and docs only.** Nothing enforces it. A runner would still
  accept the contract and print `registration commit: 5892565`
  (`perf_runners.py:186`).
- **B2, a real status field in the contract and manifest.** That changes the
  canonical payload, so every contract identity changes and every existing
  snapshot stops loading, including stored records read through
  `api/performance.py:169`, `:345`, `:409` and `scorers/performance.py:46`.
  It is a larger change to registered machinery than the amendment itself.

Pins that are invalid for as long as 100 stays in the default:

| Pin | Why it is invalid |
|---|---|
| Default contract identity `673532bc...fe95` (400 floor) | Replaced by `7a5c8dac...afce` (100 floor). Both recomputed from HEAD source and match `perf-gate-amendment-4.md:145-146`. Any contract built by `l8_contract` inherits the new one. |
| `registration_commit = "5892565"` in the contract, manifests, baseline provenance and L9 candidate manifests (`perf_contract.py:151`, `perf_manifest.py:100`, `:188`, `perf_evidence.py:184`, `perf_owner_setup.py:278`) | The commit it names registers 400-900. As provenance for the guards it is false. |
| Runner-manifest hash of `src/ledger/perf_contract.py` (`perf_manifest.py:40`) | File hash changed from `2daf2b07...ca80` (`b4194b0`) to `082e913f...224b` (HEAD). Any manifest built before `07d59ae` fails `verify_manifest` on both the file hash and `contract_sha256` (`perf_manifest.py:128`, `:134`). |
| Runner-manifest `contract_sha256` | Follows the contract identity. |
| Both saved rehearsal manifests and reports under `scratchpad/run8c-20261020/rehearsals/` | Their snapshots carry the 400 floor (`rehearsal.json:43`). They stay loadable as old snapshots but no longer describe the current default. They are rehearsal-labelled and not importable either way. |
| `docs/results/run8c-gate4c.md:68` | States `preload_memory_min_mib` is `400` at `perf_contract.py:97`, "Registered §4:321". Now wrong on value and line. |
| Any future L9 candidate manifest | `verify_candidates` requires candidate guards to equal the frozen guards (`perf_manifest.py:204`), so the unapproved floor propagates into every dose. |

Owner capture pins (`PIN_FIELDS`, `perf_runners.py:707-713`) keep their values
under B, but every contract built from them changes identity.

## 4. Recommendation

**Option A, by route A1.**

- The registration's own rule is that changes are approved and committed
  before measurement and never applied silently
  (`perf-gate-preregistration.md:112`, `:308-309`;
  `perf-gate-amendment-4.md:136-137`). A default that differs from the approved
  text while stamped with the approved commit is the exact state those rules
  exist to prevent, and no code stops `l8.py` from using it.
- B needs a status mechanism that does not exist. Building it costs more and
  touches more registered machinery than a one-line revert, to label a problem
  the revert removes.
- A loses nothing. The amendment document stays, and the implementation and
  its 21 tests sit on a branch.
- A1 over A2 because the commit is already pushed and this is a pre-registered
  experiment. An append-only history that shows the default was 100 for a
  period with no measurements, then reverted, is a better record than a
  force-pushed one.

The cost of A is real and should be stated: under 400 a closed-app pre-load
reading in the observed 156-275 MiB range refuses at preflight, exactly as the
2026-10-20 rehearsal did (`rehearsal.json:115`). That is correct behaviour. The
blocker is the owner's approval decision on Amendment 4, not code.

## 5. Judgement calls the owner must overrule if wrong

1. **400 is "the approved value" by the text, not by a code file.**
   `perf_contract.py` does not exist at `5892565`; that commit touched only the
   pre-registration and ADR-022. I compared the code defaults against the
   approved text.
2. **`07d59ae` is not an approval.** It is authored by the owner and contains
   the amendment, and the amendment asks for "an owner commit". I read "WIP:
   backup before Linux install" plus the unchanged PROPOSED status as no
   approval.
3. **Additive revert rather than a split.** The brief asked for split commands;
   A2 gives them. I recommend A1 instead for the reasons above.
4. **Restore the four test files wholesale.** A few Amendment 4 tests would
   still pass under 400 (for example
   `test_old_preload_bounds_remain_effective_when_explicitly_pinned`). I chose
   a clean return to `b4194b0` over keeping a partial set.
5. **Branch name `perf-gate-amendment-4-proposed`** is mine.
6. **`Claude outputs/ledger-run4-claude-code-prompt.md` stays tracked in A1.**
   The WIP commit swept it in; it was untracked before
   (`perf-gate-amendment-4.md:222-233`). It is unrelated to the perf gate.
   Keeping or removing it is the owner's call.
7. **The amendment document is left as written.** After A, three of its
   statements are stale: "The working-tree contract implements the proposal"
   (`:11-12`), the implementation section (`:192-219`), and "No staging or
   commit; HEAD remains `b4194b0`" (`:235`). I did not edit a PROPOSED record.
   A one-line status note at the top would fix it.
8. **If Amendment 4 is later approved, `registration_commit` needs a
   decision.** Re-applying the branch as-is would again stamp `5892565` on a
   100 MiB floor. The amendment flags this (`:148-155`) without resolving it.
9. **The Amendment 4 observations are Windows observations.** 156 MiB and the
   209-275 MiB manual readings were taken on the registered Windows desktop
   with apps closed. The registration pins native Ollama on Windows, driver
   595.97 and a Windows power-scheme GUID
   (`perf-gate-preregistration.md:147`, `:316`, `:320`). This machine now runs
   Linux, and the host sampler is Windows-only (`perf_loop.py:99`, `:107`,
   `:159`, `:276`; default `--ollama-exe` at `perf_runners.py:858`, `:861`).
   I did not port it. The consequence for this proposal: no rehearsal or L8
   can run here under either option, so there is no measurement pressure to
   keep 100, and a floor derived from Windows idle readings should not be
   approved for a Linux setup without new observations and a new registration.
   That is a larger open decision than the 100-versus-400 question.
10. **I created `.venv`** (gitignored) with
    `uv sync --frozen --extra server --python 3.13`, Python 3.13.18.
    `uv.lock` is unchanged.

## 6. UNVERIFIED

- **Source of 275 MiB.** It is the maximum of the owner-reported manual
  `nvidia-smi` readings 209, 249, 275, 245, then 249 for 16 readings
  (`perf-gate-amendment-4.md:58-64`). The amendment itself calls them
  owner-reported and not a raw trace. No raw artifact for them exists in the
  repository or `scratchpad/`.
- **Current state of `origin/perf-gate-build`.** Taken from the local
  remote-tracking ref; I did not fetch.
- **Tests outside the four files.** A text search found no other perf test
  that depends on the floor, but I did not run the rest of the suite under
  either value. Most of it needs PostgreSQL.
- **Manifests, pins or contracts on the old Windows install.** Only two
  rehearsal manifests exist under `scratchpad/`. Anything not copied across
  the reinstall could not be checked.
- **Whether this machine is the registered laptop.** I did not query the GPU.
- **The amendment's full non-slow result** (1,415 passed,
  `perf-gate-amendment-4.md:211-218`) was not reproduced.

Verified, for contrast: 156 MiB is the recorded refusal
(`scratchpad/run8c-20261020/rehearsals/rehearsal-20261020T070958258040Z/rehearsal.json:115`,
file SHA-256 `e6e7febb...5ab6a` as the amendment states), and all 163 GPU
samples in that rehearsal's journal read 156 MiB. In the rehearsal test's
parametrization, 100 and 900 are the proposed inclusive bounds, not
observations.

## Appendix - code defaults against the approved text

`perf_contract.py` at HEAD; line numbers in the pre-registration are identical
at `5892565` and HEAD for everything cited.

| Field (`perf_contract.py` line) | Default | Approved text | Match |
|---|---|---|---|
| `min_ram_gib` (95) | 3.0 | `:317` | yes |
| `max_start_temperature_c` (96) | 40.0 | `:318` | yes |
| `max_temperature_c` (97) | 70.0 | `:319` | yes |
| **`preload_memory_min_mib` (98)** | **100** | **400, `:321`, `:342`** | **NO** |
| `preload_memory_max_mib` (99) | 900 | `:321`, `:342` | yes |
| `memory_clock_mhz` (100) | 8201 | `:399-401` | yes |
| `gpu_period_s`, `host_period_s` (101-102) | 0.25, 1.0 | `:323` | yes |
| `max_gpu_gap_s`, `max_host_gap_s`, `delayed_gpu_gap_s`, `max_delayed_gpu_fraction` (103-106) | 2.0, 3.0, 1.0, 0.01 | `:324` | yes |
| `busy_threshold_pct`, `busy_consecutive_samples` (107-108) | 5.0, 2 | `:337`, `:357` | yes |
| `idle_check_s`, `idle_settle_s` (109-110) | 10.0, 2.0 | `:355-356` | yes |
| `clock_edge_exclusion_s` (111) | 1.0 | `:406` | yes |
| `warmup_min_s`, `warmup_min_requests`, `warmup_window_requests` (112-114) | 90.0, 6, 3 | `:417-420` | yes |
| `warmup_max_requests`, `warmup_max_s` (115-116) | 30, 300.0 | `:423` | yes |
| `warmup_cv_max_pct`, `warmup_mean_drift_max_pct`, `warmup_temperature_drift_max_c` (117-119) | 1.0, 1.0, 2.0 | `:420-422` | yes |
| `request_timeout_s` (120) | 120.0 | `:166` | yes |
| `scored_min_s_exclusive` (121) | 45.0 | `:427` | yes |
| `registration_commit` (151) | 5892565 | `:3` | yes |
| `algorithm_version` (152) | perf-decision/v1 | not stated in the pre-registration or ADR-022 | build identifier |
| `workload_id`, `prompt_manifest_sha256` (153-154) | perf-decode-v1, `0a40e135...` | `:194`, `:240` | yes |
| `prefill_workload_id`, `prefill_manifest_sha256`, `prefill_num_predict` (155-157) | perf-prefill-v1, `1bf95dab...`, 40 | `:247`, `:277`, `:254` | yes |
| `model`, `model_digest` (158-159) | ledger-judge-qwen3-4b-8k, `208bdc6f...` | `:188-189` | yes |
| `ollama_version`, `ollama_client_version` (160-161) | 0.35.1 | `:187` | yes |
| `num_ctx` (162) | 8192 | `:190` | yes |
| `seed`, `temperature`, `num_predict`, `num_gpu` (163-166) | 1, 0.0, 400, -1 | `:191` | yes |
| `keep_alive`, `stream`, `raw` (167-169) | 10m, true, false | `:192` | yes |
| `concurrency` (170) | 1 | `:193` | yes |
| `gpu_name` (171) | NVIDIA GeForce RTX 4050 Laptop GPU | `:320` says "RTX 4050 Laptop"; exact string not in the text | partial |
| `driver_version`, `gpu_memory_mib` (172-173) | 595.97, 6141 | `:320` | yes |
| `power_default_limit_w`, `power_max_limit_w` (174-175) | 60.0, 75.0 | `:320` | yes |
| `power_scheme_guid` (176) | 7d643745-3b0c-497d-b3cc-c8720ea1d3f9 | `:316` | yes |

`algorithm_version` and the exact `gpu_name` string have been unchanged since
the file was created in `f2b3d3d`; they are not drift introduced by `07d59ae`.
