# Run 8C Amendment 4: closed-app pre-load VRAM baseline

Status: **PROPOSED**. Written 2026-10-20 against `b4194b0` on
`perf-gate-build`. Owner approval and an owner commit are still required before
registered measurement. **L8/L9/L10: NOT MEASURED.** No hardware command,
sampler or model request was run by the agent for this amendment.
Implementation reverted on 2026-11-11 (owner decision, Option A). Superseded by the planned Linux amendment; its Windows readings are not reused.

This is a proposed override of only the unloaded/pre-load lower VRAM bound in
[pre-registration section 4](perf-gate-preregistration.md#4-conditions-thermal-coverage-and-empirical-warm-up).
The approved text at `5892565`, Amendment 3 and
[ADR-022](../adr/022-performance-gate.md) remain unchanged as history. The
working-tree contract implements the proposal; that does not record approval.

## Purpose of the two bounds

Section 4 calls the unloaded `memory.used` envelope an exogenous check around
the exploratory 630 MiB desktop baseline, intended to flag pre-existing foreign
allocation after verifying model absence. It explicitly leaves sensitivity and
false alarms UNVERIFIED. It does not give independent failure definitions or
calibrations for the lower and upper bounds.

- `preload_memory_max_mib = 900`: allocation above the expected unloaded
  envelope suggests pre-existing competing GPU allocation or incomplete VRAM
  release. It refuses with exit 2. Model absence remains a separate mandatory
  check; a value below 900 does not prove no model or foreign allocation exists.
- `preload_memory_min_mib = 400`: allocation below the old expected desktop
  baseline refuses an unexpectedly low environment/measurement state. This is
  a baseline-consistency interpretation, not an explicit claim in section 4
  that lower allocation proves competing load. A low reading alone cannot
  establish foreign allocation. Closing desktop apps can legitimately reduce it.

[Amendment 3](perf-gate-preregistration.md#amendment-3--separate-ollama-residency-from-whole-gpu-allocation)
keeps this pre-load guard independent of loaded-model checks. Whole-GPU memory
can never by itself trigger `residency_changed`. After load, only a mismatch in
Ollama's frozen processor split/model size triggers that regression (exit 1);
matching Ollama fields with whole-GPU memory outside its separately frozen
interval give `vram_envelope_exceeded`, a suspicion/exit 2. This amendment
changes none of that classification or precedence.

## Observations available before this proposal

All observations below are **owner-run exploratory diagnostics, NOT EVIDENCE**
for L8/L9/L10. Rehearsal artifacts retain their label
**FAKE-LABELLED REHEARSAL - NOT EVIDENCE**, despite using real hardware.

The agent read the existing
[`rehearsal.json`](../../scratchpad/run8c-20261020/rehearsals/rehearsal-20261020T070958258040Z/rehearsal.json)
without executing its protocol. It records `synthetic_transport: false`,
`short: true`, `closed_file_status: OWNER_REVIEWED`, `requests: []`,
`preload_vram_invalid` with 156 MiB outside 400-900 MiB, and
`vram_settle_timeout`. Its verdict is `INCOMPLETE_NOT_EVIDENCE`, exit 2.
The refusal happened before any cold, warm-up or scored generation request;
metadata and the model-unload operation had already happened. It establishes
no throughput, stabilization, loaded clocks or full-path gap result under load.
The inspected report's SHA-256 is
`e6e7febbf316ddfb916c097477f62700241b19b10a7f9951731f29012ca5ab6a`.

The owner separately supplied this 2026-10-20 approximately 12:47-12:50 IST
observation: deny-list apps closed, `/api/ps` empty, Acer power scheme,
`nvidia-smi` queried every 10 s for approximately three minutes. Memory readings
were 209, 249, 275, 245 MiB, then 249 MiB for 16 readings. P-state was P8 except
three P5 readings and one P0 at 12:49:00 (42 C); the reported temperature trend
was 41 to 39 C. These are owner-reported readings, not a raw trace independently
verified by the agent. The union of supplied manual observations and the
rehearsal's 156 MiB reading is **156-275 MiB**. The old apps-open idle reference
was approximately 630 MiB. Reduced desktop allocation is consistent with the
change, but these observations do not isolate a cause for the 156-versus-249
difference or prove it cannot recur at other values.

## Proposed bound and rationale

| Contract field | Approved default before amendment | Proposed default |
|---|---|---|
| `preload_memory_min_mib` | 400 MiB | **100 MiB** |
| `preload_memory_max_mib` | 900 MiB | **900 MiB**, retained |

Use the inclusive **100-900 MiB** envelope only while the model is verified
absent, with the existing complete pre-load trace check. The proposed floor
is 56 MiB below the observed 156 MiB minimum; the 275 MiB observed maximum is
625 MiB below the retained ceiling. A rounded 100 MiB floor provides downward
margin without pretending that 156 MiB is a measured physical minimum. This
is a design judgement, not a confidence interval or a calibrated telemetry
fault detector. Readings below 100 MiB still refuse; unreadable/invalid readings
and model presence still refuse through the existing checks.

There is no observation of a legitimate unloaded reading above 900 MiB, so the
audit gives no basis to increase that ceiling. Retaining it preserves the old
absolute excess-allocation bound. It also leaves more headroom over the new
idle baseline, so smaller foreign allocations can fit within the envelope;
the guard is not equally sensitive relative to both desktop baselines. No new
relative ceiling is inferred from this short idle trace. Foreign CUDA coverage,
post-load allocation and the false-alarm/sensitivity properties remain
UNVERIFIED. The lower floor deliberately admits low allocation that the old
baseline-consistency rule rejected; it does not improve excess-load detection.

## Audit of guards affected by the closed-app protocol

Sources below refer to the retained approved
[pre-registration](perf-gate-preregistration.md), principally section 4,
Amendments 2/3 and section 5's residency construction. Runtime values are from
`GuardParameters`/`PerfContract` in `src/ledger/perf_contract.py` at `b4194b0`;
checks were traced through `perf_preflight.py`, `perf_protocol.py` and
`perf_gate.py`. Not every value was empirically calibrated: the registration
calls these design judgements informed by exploratory observations. The audit
distinguishes those from bindings that do not yet have numerical values.

| Guard / source | Current value before Amendment 4 | Closed-app risk and disposition |
|---|---|---|
| Pre-load lower VRAM; section 4 Pre-load VRAM / exogenous memory bullet, Amendment 3 | 400 MiB | **Observed refusal at 156 MiB**; apps-open 630 MiB reference is unsuitable for the new idle environment. Propose 100 MiB only. |
| Pre-load upper VRAM; same sources | 900 MiB | Lower idle allocation cannot itself exceed an upper bound. Larger relative headroom reduces sensitivity to small foreign allocations; keep 900, disclose this limit. |
| Loaded whole-GPU interval / Ollama residency; Amendment 3, section 5 Residency contract | `loaded_memory_interval`, `expected_residency` both unbound; historical 3,900-4,900 MiB guard withdrawn | Do not reuse the apps-open loaded pilot or subtract the idle difference. Bind the loaded min/max from valid closed-app L8 observations; exact Ollama split/size separately. Variability/foreign-load sensitivity remain UNVERIFIED. |
| Non-Ollama GPU engines; section 4 Competing work | Utilization above 5 on the 0-100 scale in two successive nominal 1 s host samples; idle pilot maximum 1.4 | Upper threshold, so less desktop activity should not cause a new low-side refusal. No minimum activity is required. Closed-app counters can be empty but must remain readable. No new calibration/foreign CUDA guarantee; retain. |
| No-request GPU utilization; section 4 idle bullet | Same threshold 5 on the 0-100 scale, two successive checks; 10 s pre-load idle, first 2 s ignored | Lower idle utilization is admitted. Brief P5/P0 does not alone prove utilization above the bound; the owner trace supplied no utilization series. Two sustained busy readings can still refuse. Retain; sensitivity/lag UNVERIFIED. |
| Active memory clock / alignment; section 4 clocks paragraphs | Exactly 8,201 MHz during observable decode; otherwise exclude first/last 1 s of each request | Derived from 633 exploratory P0 samples, not a minimum idle clock. Closed apps may permit deeper idle states and affect wake latency. Idle P8/P5/P0 transitions do not by themselves violate this active-only bound, but active wake/clock behavior with both samplers is untested. Retain; 8,001 MHz max-clock metadata is not a replacement. |
| P-state, SM clock, throttle bits; section 4 idle/throttle paragraphs | No fixed P-state or SM-clock bound; readable state and positive clocks required. Only idle bit `0x1` / SW power-cap bit `0x4` permitted; other bits refuse | Idle P8 and P0 with idle bit are explicitly allowed; P5 itself is not prohibited. No idle memory-clock equality to 8,201. An unreadable/zero clock or disallowed bit still fails; new idle/wake distributions have not been validated. Retain. |
| AC/scheme/settings/fan mode; section 4 Power / Hardware | AC online; Acer GUID `7d643745-3b0c-497d-b3cc-c8720ea1d3f9`; exact frozen settings hash and recorded mode | App closure should not change the intended configuration but closing Acer UI must not stop required services or reset mode. Owner reports Acer scheme, not a full settings/mode comparison. Pin under final app state; same-GUID settings changes during a run remain an acknowledged blind spot. Retain. |
| Default/max power limits; section 4 Hardware / clocks | Readable 60 / 75 W; configured `power.limit` N/A allowed | Capability/settings pins, not idle draw floors. Lower desktop consumption does not violate them; the rehearsal metadata still reports 60/75 W. Retain; effective cap/boost/CPU coupling not established. |
| Power draw; Amendment 2 and section 4 Power draw | RECORD-ONLY, no validity interval; former 70-77 W draw guard withdrawn | A closed desktop may lower draw, but draw alone must not refuse. Do not restore the withdrawn idle/active profile as a guard. Retain. |
| Start temperature; section 4 Cold starting temperature / run step 1 | At most 40 C, informed by pilot 34-36 C | **Owner reports 41-42 C even with apps closed**, so valid start is not assured. Closed apps are expected to reduce heating, not guarantee cooling. Current runner waits for at most 40 C before starting the monitored run (600 s build timeout); supplied trace ends at 39 C. Retain 40; persistent failure requires review, not a silent relaxation. |
| During-run temperature; section 4 temperature row | At most 70 C at every monitored sample; pilot max 63 C over 90 s | Less background heat should not itself exceed an upper bound; prolonged combined-path heating is UNVERIFIED. Do not infer thermal headroom from three minutes idle. Retain. |
| Thermal/warm-up stability; section 4 warm-up steps 2-4 | At least 90 s / six requests; two windows of three, CV and mean drift each at most 1 on the registered percent scale, median temperature drift at most 2 C; maximum 30 requests / 300 s; post-score idle 60 s then three diagnostics | Changed idle/wake/thermal state can change time to plateau and diagnostic behavior. Empirical stability still required, never assumed from lower idle VRAM. No warm-up or idle cut; retain all limits. |
| RAM and process identity; section 4 RAM / checklist / observable load | At least 3 GiB RAM; frozen remaining GPU-process identities, no unexpected identity, no competing jobs | Closing apps should free RAM/remove optional contexts; there is no minimum count of engines/processes. Capture the final closed-app allowlist, preserve required services. A surviving/new GPU process outside that list still refuses; no automatic allowlist edits. Retain. |
| Telemetry coverage; section 4 Telemetry / Coverage | GPU target 0.25 s, host 1 s; maximum gaps 2 / 3 s; GPU intervals over 1 s limited to fraction 0.01 of monitored time | Lower desktop activity does not justify a changed cadence or gap bound. Wake/counter scheduling under the complete loaded path remains unverified; the aborted rehearsal sampled no inference. Retain; 15 s startup remains an unregistered build parameter. |
| Workload timing validity; section 2 timeout, section 4 steps 2-3 | 120 s/request; scored span strictly over 45 s; warm-up timing above | App closure could alter speed, heating or short-output durations. No absolute decode-rate guard exists; the prescribed workload still must satisfy these timing bounds. Retain; no speed or timing measurements from this refused rehearsal. |

No additional numerical guard change is justified by these observations.
Generation `temperature=0` is a workload pin, not the GPU temperature limit;
it is unchanged, as are every workload, decision, target and kill rule.

## Pre-measurement status and hash consequences

The refused rehearsal contains zero generation records and is excluded from
all imports as rehearsal data. The owner reports no L8/L9/L10 measurement has
started. This proposal is informed by exploratory environment readings before
registered baseline/detection/false-block data exist. It is not a repair of a
measured failed gate or a retrospective change to an accepted run. Approval
and commitment must precede L8; this document grants no execution authority.

`PerfContract.canonical_json()` includes every guard, and `sha256` hashes that
payload with its existing domain prefix. Changing 400 to 100 therefore gives
a different contract identity even though the workload hashes, algorithm
version and decision implementation are unchanged. For otherwise default,
unbound contracts with the existing `registration_commit=5892565`:

- Old 400 MiB floor: `673532bc82c3918776f76a5e95907771173f762020527c44fcce7c8ac7bcfe95`.
- Proposed 100 MiB floor: `7a5c8dac2ae938abd96486e5830beb8d3babebe6dbb08f598a70a57038c6afce`.

These are illustrative unbound default identities, not approved execution
pins. Adding the eventual amendment registration reference or capture pins
will change them again. No future commit SHA is invented here, and the
existing registration field is not proof that Amendment 4 is approved.
Before registered execution, the owner must record the amendment's approval
and committed provenance in the execution contract/records, then regenerate
the affected contract snapshots and runner manifests. Rebuild against the
final code, deny list and pins; do not edit old artifacts to fit the proposal.

The runner manifest hashes **23 files**, including `perf_contract.py`; the set
is unchanged. Its contract-file hash changes, and manifests built for the new
contract also change `contract_sha256` and their document hashes. Existing
manifests fail verification against the edited source even if an old 400 MiB
contract is supplied. Loading an intact old snapshot preserves its explicit
400 MiB floor and old identity: it does not acquire the new default. No frozen
contracts, manifests, preregistration text or historical rehearsal artifacts
are rewritten by this work. Tests/docs are outside the runner hashed-file set.

## Judgement calls and remaining limits

1. Choose a rounded 100 MiB floor rather than the observed minimum or zero:
   56 MiB downward margin admits 156 MiB while retaining a conservative
   low-reading consistency check. Its physical/telemetry meaning is not
   calibrated; no confidence or guaranteed false-alarm rate is claimed.
2. Interpret the old lower bound as baseline consistency because section 4
   supplies no separate lower-bound failure rationale. Do not portray low
   allocation as proof of competing load or infer a driver fault from it.
3. Retain 900 MiB and every other guard, including 40 C start and 8,201 MHz
   active clock. There is no evidence supporting their relaxation. Disclose
   reduced relative excess-allocation sensitivity and possible start-temperature
   refusal rather than proposing further changes from idle observations.
4. Treat the supplied manual readings as owner-reported and the locally read
   rehearsal as exploratory. Neither establishes a causal app-allocation model,
   post-reboot distribution, full-load gap/clock stability or L8-L10 outcomes.
5. Preserve historical approved documents and registration SHA; explicitly mark
   the code override PROPOSED. Owner approval/commit and final provenance/pins
   are outstanding; no automatic migration or registration claim is added.

UNVERIFIED: idle variability across reboots/sessions, behavior below 156 MiB,
foreign allocation/CUDA sensitivity, loaded intervals and residency bindings,
whole-path inference liveness, active memory clocks, sustained thermal/warm-up
behavior, and all L8/L9/L10 results. The new floor is proposed environment
tolerance, not evidence that the gate is ready or that a real run will pass.

## Implementation and verification

Only `src/ledger/perf_contract.py` changes in runtime source: the default floor
and its provenance comment. Tests cover the inclusive 100/900 endpoints,
owner-observed 156-275 MiB values, below/above-bound refusal in both evidence
summary and full idle trace, fake full-protocol progress through VRAM settling,
and preservation of old snapshot identity/explicit bounds. The original
preflight and decision implementations are unchanged.

Affected tests: **243 passed, 0 failed, 1 warning in 18.60 s**:
`python -m pytest tests/test_perf_contract.py tests/test_perf_gate.py
tests/test_perf_preflight.py tests/test_perf_rehearsal.py -q`.
JUnit: `scratchpad/amendment-4-affected-20261020.xml` (zero failures/errors).
Ruff check and format check pass for the five changed Python files;
`git diff --check` passes and all six changed/new files have LF newlines.
An AST comparison against HEAD confirms the contract module differs only in
the proposed floor and its module provenance comment. The pre-registration,
ADR-022, decision core and every other runtime source file have zero diff.

Full non-slow suite, run once after the implementation and affected tests:
**1,415 passed, 0 failed, 7 deselected, 1 warning in 656.59 s**, exit 0.
Command: `.venv/Scripts/python.exe -u -m pytest -m "not slow" -q`, with
`--junitxml=scratchpad/amendment-4-non-slow-20261020.xml` and the existing native
PostgreSQL 16.2 test service on loopback port 55433. Process-local
`LEDGER_TEST_DATABASE_URL` selected the existing `ledger_test` database.
Log: `scratchpad/amendment-4-non-slow-20261020.log`. JUnit independently confirms
1,415 tests, zero failures/errors/skips; seven slow tests were deselected.
Both test runs emit the existing Starlette TestClient/httpx deprecation warning.
No real hardware validation is part of these tests. Slow tests remain unrun.

Final `git status --short` (`Claude outputs/` was present before this task and
was left untouched):

```text
 M src/ledger/perf_contract.py
 M tests/test_perf_contract.py
 M tests/test_perf_gate.py
 M tests/test_perf_preflight.py
 M tests/test_perf_rehearsal.py
?? "Claude outputs/"
?? docs/results/perf-gate-amendment-4.md
```

No staging or commit; HEAD remains `b4194b0`.
