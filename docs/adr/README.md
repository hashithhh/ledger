# Architecture decision records

Each record says what was chosen, what it was chosen over and what it costs. 001 to 008 were settled before the
build. Records marked provisional can still change once there is a measurement.

| ADR | Decision | Status |
|---|---|---|
| [001](001-human-in-loop-not-fully-automatic-promotion.md) | Human-in-loop promotion, not fully automatic | Accepted |
| [002](002-dedup-by-embedding-similarity-not-exact-match.md) | Dedup by embedding similarity, not exact match | Accepted |
| [003](003-per-turn-scoring-not-just-final-output.md) | Per-turn scoring, not just final-output | Accepted |
| [004](004-thin-service-not-a-cli.md) | Thin service (Postgres + API + review queue), not a CLI | Accepted 2026-09-29 |
| [005](005-promotion-requires-a-human-supplied-expected-behaviour.md) | Promotion requires a human-supplied *expected behaviour* | Accepted 2026-09-29 |
| [006](006-judge-model-choice.md) | Judge model choice | **Accepted (owner, 2026-10-01)** |
| [007](007-postgres-backed-queue-not-redis-celery.md) | Postgres-backed queue, not Redis/Celery | Accepted 2026-09-29 |
| [008](008-claim-prior-art-narrow-the-wedge.md) | Claim prior art; wedge = gated promotion + dedup + published judge reliability | Accepted 2026-09-29 |
| [009](009-ingest-idempotency-and-bounds.md) | Ingest idempotency (201 + replay header, 409 on conflict) and body/turn bounds | Provisional |
| [010](010-ingest-saturation-rule.md) | Ingest saturation rule: 429 + Retry-After 5 s at 10,000 pending jobs | Provisional |
| [011](011-queue-lease-retry-and-dead-letter.md) | Queue lease 300 s, 5 attempts, exponential backoff, dead-letter, worker DB-outage backoff | Provisional |
| [012](012-score-identity-versioning-and-judge-config.md) | Score identity = (turn, scorer, scorer_version); config-driven judge | Provisional |
| [013](013-run-a-case-tradeoff-options.md) | Trace content stored only on per-project opt-in | Provisional (owner kept it, 2026-09-30) |
| [014](014-client-retry-and-bounded-send-queue.md) | Client retries and the tracer's bounded send queue | Provisional |
| [015](015-cold-start-guard.md) | Cold-start guard: first 30 scores per (project, scorer) are low_confidence | Provisional |
| [016](016-case-threshold.md) | Case threshold: a score strictly below 0.5 proposes a candidate case | Provisional |
| [017](017-dedup-default-off.md) | Candidate dedup defaults to recording signatures only (after L4 fired) | Provisional — owner decides |
| [018](018-flake-policy.md) | Flake policy: 3 attempts per case, a majority (2 of 3) must pass | Provisional |
| [019](019-exit-code-contract.md) | Exit codes 0 pass / 1 regression / 2 judge-infra; a regression outranks an error | Provisional |
| [020](020-pin-replay-scorer-version.md) | Pin scorer versions in regression-run snapshots; mismatch is exit 2 | Implemented 2026-10-08 |
| [021](021-opt-in-decomposed-task-completion.md) | Frozen L1b task completion as an explicit opt-in; default adoption awaits L3 | Implemented 2026-10-08 |
| [022](022-performance-gate.md) | Performance contracts in the promotion and regression flow | Approved 2026-10-16 |
| [023](023-cost-per-job-must-not-grow-with-history.md) | The cost of a job must not grow with the finished history | Accepted 2026-12-22 |
| [024](024-api-key-roles.md) | API keys have a role: agent, ci, reviewer or full | Accepted 2026-12-22 |
| [025](025-content-retention-and-erasure.md) | Stored content expires, and one conversation can be erased | Accepted 2026-12-22 |
| [026](026-metadata-only-repeats-and-scorer-upgrades.md) | Tell repeats apart without storing arguments, and a way to upgrade a pinned scorer | Accepted 2026-12-22 |
| — | Apache-2.0 license | Accepted |
| — | Scope to evaluation, not observability | Accepted |
