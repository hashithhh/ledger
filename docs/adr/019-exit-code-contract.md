# ADR-019: Exit-code contract of the CI gate — 0 pass, 1 regression, 2 judge/infra failure

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30). Vault item 4.3:
"`0` no regression · `1` regression · `2` judge/infra failure (never silently pass)".

## Decision

`ledger run` (and the GitHub Action, which wraps it) exits with:

| Code | Run state | When |
|---|---|---|
| 0 | `passed` | every promoted case passed under the flake policy (ADR-018); an empty suite passes |
| 1 | `regressed` | at least one case **failed**: most attempts scored below the case threshold, or the agent crashed |
| 2 | `error` / none | no case failed, but a case could not be decided: its attempts could not be scored (dead scoring job: judge down, retries exhausted), or it has no stored input to replay (metadata-only project, ADR-013); also: run not decided before `--timeout` (no worker), API unreachable or rejecting the key, agent or its documents unloadable |

- **Precedence: a confirmed regression outranks an infra error** (exit 1 over 2). A failing case is a
  fact the author must act on regardless of what else broke; reporting "infra error" would invite a
  retry that hides it.
- Nothing maps to 0 unless every case was scored and passed: "never silently pass".
- `ledger diff A B` is informational and exits 0 (2 on API errors).

## Why

- A CI system needs to tell "your change broke something" (1) from "the gate itself is broken" (2):
  the first blocks a merge, the second pages whoever runs Ledger.

## Finalize after

- L6 and real CI use (owner): whether teams want exit 2 to block or to be advisory; that is a CI
  configuration choice on top of this contract, not a change to it.
