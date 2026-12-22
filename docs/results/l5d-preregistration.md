# L5d: does the gate still work when content is erased after scoring?

Written 2026-12-22, before the run. The harness (`python -m ledger.bench.l5 --content scored`) is committed
with this file. It has not been run with this option.

## Why

L5 caught 5 of 5 planted regressions with every conversation stored for ever. L5c caught 1 of 5 with nothing
stored. The `scored` policy (ADR-025) keeps content only until it has been scored and reviewed. If the gate
still catches everything, a project no longer has to choose between privacy and detection.

## Method

The same workload, planted regressions, simulated reviewer and rule-based judge as L5. One difference: the
project's policy is `scored`, and expired content is erased after every batch of scoring, which is as early
as the policy allows. So promoted cases run on the question kept with the case, not on the stored trace.
After the last run the harness looks through every table for what is left.

L5 (stored for ever) and L5c (metadata only) are run again on the same code, because both programmatic
scorers are now version 2 (ADR-026). Their published targets do not change.

## Targets

| Row | Target | Kill threshold |
|---|---|---|
| L5d: planted regression kinds caught | 5 of 5 | fewer than 5 |
| L5d-b: false blocks in 20 gate runs of the unchanged agent | at most 5% | more than 20% |
| L5d-c: turns still holding content at the end | 0 | 1 or more |

## Expected

5 of 5, 0 of 20 and 0 turns. The agent and judge are deterministic, so L5d-b mostly shows that nothing
broke. A miss in L5d would mean that something the gate needs is lost when content goes.

This says nothing about real agents, real judges or real reviewers, as with L5.
