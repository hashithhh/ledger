# Ledger: current thin-service architecture

Ledger is a FastAPI service, PostgreSQL, crash-safe workers, a React review page, and thin CLI and GitHub
Action clients.

~~~mermaid
flowchart TD
  Agent[Agent under test] --> Adapter[Nexus manifests / OTel / trace decorator]
  Adapter --> API[POST /v1/traces: project API key, idempotency, bounded ingest]
  API --> PG[(Postgres: traces, turns, jobs, scores, cases, audit)]
  PG --> Worker[Worker: SKIP LOCKED, lease fencing, capped retries]
  Worker --> Scores[Four scorers: value, rationale, low_confidence]
  Scores --> Candidates[Low score: snapshot and candidate case]
  Candidates --> Review[React review queue: expected behaviour and reason]
  Review --> Suite[Promoted cases]
  Suite --> Run[ledger run / GitHub Action]
  Run --> Replay[Invoke agent k times; score with pinned version]
  Replay --> Exit[0 pass / 1 regression / 2 infrastructure error]
~~~

Trace identity is frozen: SHA-256 over the project, trace ID and turn index with an unambiguous
encoding. The payload fingerprint detects conflicting retries. Project identity comes from the
authenticated API key; client payloads cannot choose another project. Keys are hashed at rest, and each has
one role: the agent's key can only send traces, and the CI key cannot approve a case (ADR-024).
Judge credentials come from environment variables; Ledger does not persist a judge-key database.

Queue claims use FOR UPDATE SKIP LOCKED. Leases fence stale workers, and scoring is persisted
atomically with job completion. Retry caps and dead jobs preserve infrastructure failures.
Postgres is the queue; Redis and Celery are outside scope. Claiming a job, the backlog check and the
cold-start check read only active jobs and a bounded number of scores, so their cost does not grow with the
finished history (ADR-023). One worker process can score several jobs at once.

The four dimensions are task completion, groundedness, tool-call correctness and path efficiency.
The first two use an OpenAI-compatible judge; the latter two are programmatic. Path efficiency
uses a supplied expected step count, not a computed optimal plan. Docker Compose and the Helm chart
default task completion to the frozen L1b decomposed implementation (ADR-006a, accepted 2026-11-26,
provisional until L3); the library default and `LEDGER_TASK_COMPLETION_MODE=original` keep the P0
prompts. Every score includes a rationale and confidence flag.

Content storage is off by default. Metadata-only projects cannot run content-dependent scorers;
promotion needs a reviewer-supplied replay input. A project that stores content gives it a lifetime, and
workers erase it afterwards; an operator can erase one conversation with every copy (ADR-025). Results that
arrive after an erase are dropped by the same lease fence that handles crashed workers.
Dedup signatures are recorded, but folding remains off after failed precision measurements.
Neither pgvector nor object storage is required.

Promotion requires a human's expected behaviour and reason, and decisions are audited. Automated
promotion exists only in explicitly synthetic test fixtures with a simulated reviewer.
The page shows cases to review, approved tests and gate runs. Score-trend dashboards and user accounts are
outside scope.

Each run snapshots its promoted cases, thresholds, inputs, expectations and scorer versions.
A changed version produces an infrastructure error rather than a valid comparison (ADR-020), until an operator
accepts the new version for the suite, which is audited (ADR-026).
The agent is re-invoked, and the existing k/majority policy handles repeated attempts.

Everything starts with docker compose up. The CLI and Action call the API; they do not implement a
second scoring system. Nexus application code is unchanged, and its manifests do not record per-turn
tool calls. All present trace measurements are labelled scripted, synthetic, or owner usage; none
is evidence of production traffic. See the [results ledger](results-ledger.md).
