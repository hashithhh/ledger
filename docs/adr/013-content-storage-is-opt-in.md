# ADR-013: Trace content is stored only on per-project opt-in

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30).
Implements the vault's "Security + data boundary (MVP)" section, which the Architecture note marks
as still load-bearing: *"Trace payloads metadata-only by default … Full input/output content stored
only on workspace opt-in."* and *"isolation derived from auth token claim only, never
client-supplied."*

## Decision

- `projects.store_content` defaults to **false**. With it off, a turn keeps only metadata: tool-call
  names, error flags, durations, declared tool schemas, model name, `expected_min_steps`. Question,
  answer, retrieved context and tool arguments/results are **not stored**; a table CHECK
  (`metadata_only_has_no_content`) enforces it.
- The **project comes from the API key** only; a `project` field in a payload is rejected (422).
- Scorers that need content (task completion, groundedness) are **not enqueued** for metadata-only
  projects; if one runs anyway it raises `NotScorable` and the job is dead-lettered. The
  programmatic scorers run on metadata with `low_confidence = true` where arguments are missing.

## Consequence to decide (owner)

A default install scores nothing with the LLM scorers until a project opts in. That is the vault's
stated default, applied literally. If the owner prefers content storage on by default for a
self-hosted tool, that is a one-line migration change plus an update to the vault.

## Owner decision (2026-09-30)

Kept: content storage stays **off by default**. Test projects and the seeded-failure example agent
opt in explicitly; the README says so.
