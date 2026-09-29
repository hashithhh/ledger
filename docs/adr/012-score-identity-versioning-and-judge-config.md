# ADR-012: Score identity, scorer versioning, judge configuration

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30).
The scorer interface itself is owner-owned (vault 2.2 🧑; `src/ledger/scorers/base.py`).

## Decision

- **Every score is `(value ∈ [0,1], non-blank rationale, low_confidence)`** plus `details`. Enforced
  twice: `Score.__post_init__` and table CHECKs (`value` finite and in range, rationale non-blank).
- **A score's identity is `(turn_id, scorer, scorer_version)`**, UNIQUE in `scores`. Writes are
  `INSERT … ON CONFLICT DO NOTHING` inside the job-completing transaction (ADR-011).
- **`scorer_version`** changes whenever the result could change:
  - LLM scorers: `llm-<name>/v1/prompt-<sha256[:12] of the prompt>/judge-<model>`
  - programmatic: `prog-<name>/v1`, bumped by hand when logic changes.
  Changing a prompt or judge model therefore never silently overwrites an older score.
- **LLM scorers use the P0 canonical prompts byte-for-byte and the probe's strict parser**
  (parity-tested against `probe/`): no fence stripping, no coercion, one retry on a parse
  failure, then the job fails and the queue retries it.
- **`NotScorable`** (e.g. content not stored, turn deleted, scorer not enabled) dead-letters the
  job immediately: retrying cannot help.
- **Judge config** is environment-driven: `LEDGER_JUDGE_BASE_URL`, `_MODEL`, `_API_KEY_ENV` (the
  *name* of the env var), `_TEMPERATURE`, `_EXTRA_BODY`, `_MAX_TOKENS` (1024), `_TIMEOUT_S` (120).
  **Temperature has no default**: configuring a judge without it is an error. `extra_body` may not
  override model, messages, temperature or max_tokens.
- **Self-preference**: a judge whose model equals `LEDGER_AGENT_MODEL` logs a warning at start.

## Numbers to revisit

- `max_tokens` 1024 and timeout 120 s come from P0 settings; finalize from the P0 run's observed
  `finish_reason` and latency distribution.
- ADR-006 (judge choice) is pending; nothing here chooses a judge.
