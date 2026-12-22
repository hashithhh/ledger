# ADR review checklist (owner)

Written 2026-10-02 from the repo only (ADR texts, `docs/results-ledger.md`, `BUILD_STATE.md`). For each
provisional ADR, plus ADR-006 and ADR-013b: the decision, its stated assumptions, the measurement that would
overturn it, and one question to answer cold, without the file open. "Measured so far" cites ledger rows
only.

---

## ADR-006 — Judge model choice (Accepted by the owner 2026-10-01)
- **Decision:** the local `ledger-judge-qwen3-4b-8k` is the default for **groundedness only**; there is **no
  measured default for task_completion**. Groq `openai/gpt-oss-120b` is a measurement instrument only.
- **Assumptions:** P0 v2's 15 turns (7 synthetic, 8 owner-usage) represent the noise; σ at temperature 0.3
  across 3 paraphrases is the right noise measure; labels written by Claude are an acceptable stand-in until L3.
- **Measured so far:** local TC FIRE (σ_B 0.305; replicate 0.291), GR PASS (σ_B 0.098); Groq TC AMBER (σ_B
  0.171) on 7 synthetic turns only, GR PASS (0.067).
- **Would overturn it:** L1b (decomposed TC scorer, pre-registered; **not measured yet**) under its
  pre-registered decision rule; L3 (blind owner labels): a groundedness ρ < 0.4 would kill the groundedness default.
- **Cold question:** why is σ_A = 0.000 not reassuring, and what does σ_B measure that σ_A does not?

## ADR-009 — Ingest idempotency and bounds
- **Decision:** key = (project from the API key, `trace_id`); fingerprint = SHA-256 of canonical JSON;
  identical replay → 201 byte-identical + `Idempotent-Replay: true`; different payload → 409; 413 over
  5,000,000 bytes; 411 without Content-Length; 422 over 200 turns.
- **Assumptions:** clients are at-least-once and retry blindly; traces are immutable; 5 MB / 200 turns are
  guesses (stated as such); 201-on-replay is a judgement call.
- **Measured so far:** load test (4.7): 1500/1500 created, 0 errors, on synthetic traces. No replay or
  conflict rate measured; no real trace sizes.
- **Would overturn it:** real trace sizes near or over 5 MB / 200 turns; a client that legitimately
  re-sends a changed trace under the same id (then 409 is wrong for it).
- **Cold question:** why is a replay answered with the same bytes and status instead of 200 "already
  exists", and what breaks if the fingerprint ignores key order but not `1` vs `1.0`?

## ADR-010 — Ingest saturation (429 + reject counter)
- **Decision:** when queued+running jobs ≥ `LEDGER_MAX_PENDING_JOBS` (10,000), a **new** trace gets 429
  `saturated`, `Retry-After: 5`, nothing written, counter incremented; replays and conflicts still answered.
- **Assumptions:** the scoring backlog is the resource that saturates; a soft bound is acceptable (overshoot
  ≤ concurrent requests × turns × scorers); 10,000 and 5 s are guesses.
- **Measured so far:** load test recorded **0 × 429**, so saturation was never triggered under measurement.
- **Would overturn it:** a load run that drives the backlog past the limit and shows either unbounded
  overshoot or the `count(*)` cost dominating ingest latency.
- **Cold question:** why does a saturated server still answer a replay, and where exactly is the race that
  makes the bound soft?

## ADR-011 — Queue lease, retry cap, backoff, dead-letter
- **Decision:** claim = `FOR UPDATE SKIP LOCKED` lease; fencing on (`locked_by`, `attempts`); visibility
  timeout 300 s; 5 attempts; backoff 5/10/20/40 s; dead-letter on final failure or final-lease expiry; worker
  waits out DB outages (cap 30 s); score write idempotent and in the completing transaction.
- **Assumptions:** 300 s exceeds the slowest honest judge call (the ADR cites a 113 s P0 cold load; the L1b
  `check` later measured a 68.6 s cold load); 5 attempts ride out short judge outages.
- **Measured so far:** L7 0 lost / 0 double-scored over 100 kill trials (and a re-run), **with a fake judge
  and a 2 s visibility timeout**, not 300 s.
- **Would overturn it:** any lost or double-scored turn in a crash test; real judge latency tails near 300 s
  (pre-emption of live workers); a judge outage longer than ~75 s of backoff dead-lettering good jobs.
- **Cold question:** a worker's lease expired and another worker re-claimed the job; the first worker now
  finishes. Walk through exactly why its score is not written.

## ADR-012 — Score identity, scorer versioning, judge config
- **Decision:** score = (value in [0,1], non-blank rationale, low_confidence) + details; identity
  (turn_id, scorer, scorer_version) UNIQUE; LLM scorer version embeds the prompt hash and judge model;
  canonical P0 prompts byte-for-byte with the strict parser; `NotScorable` dead-letters at once; judge config
  from env, temperature required; self-preference warning.
- **Assumptions:** `max_tokens` 1024 and timeout 120 s from P0 settings (to be finalized from P0's
  finish_reason/latency).
- **Measured so far:** P0 v2 used max_tokens **2048** with 0 truncations; v1 used 1024 with 0 parse
  failures; local p50 latency 1.20 s, Groq p50 0.72 s (P0 v2). The service default (1024) has not been
  re-decided against these.
- **Would overturn it:** truncations (`finish_reason=length`) at 1024 on real turns; judge latency tails over
  120 s.
- **Cold question:** you change one word in the groundedness prompt. What happens to the scores already in
  the table, and to the next score for the same turn?

## ADR-013 — Content storage is opt-in (owner kept: off by default)
- **Decision:** `projects.store_content` defaults to false; metadata-only turns keep tool names, error flags,
  durations, schemas, model, `expected_min_steps`; DB CHECK enforces it; project only from the API key;
  content-needing scorers are not enqueued for metadata-only projects.
- **Assumptions:** the vault's data-boundary rule applies literally to a self-hosted tool.
- **Measured so far:** nothing on metadata-only projects (L5/L5b used a project that opted in). L5c is
  pre-registered for this and **not run**.
- **Would overturn it:** L5c showing the metadata-only gate catches almost nothing (prediction 1/5); real
  users never opting in (no LLM scores at all).
- **Cold question:** on a default install, which of the four scorers ever run, and what can the gate catch?

## ADR-013b — Content-off × run-a-case (Accepted: option B, owner 2026-10-01)
- **Decision:** for a metadata-only case, promotion **requires** a reviewer-supplied replay input, stored on
  the case only, audited by hash; eval runs use `COALESCE(snapshot input, replay_input)`.
- **Assumptions:** the reviewer's typed input is close enough to the original; outputs/context still never
  stored; no input hash exists to check fidelity (adding one touches OWNER modules).
- **Measured so far:** code + tests written (commit d8a3aee) and **not run**; L5c (prediction 1/5 kinds
  visible in metadata, 0/20 false blocks) **not run**.
- **Would overturn it:** L5c catching ≤ 1/5 confirms the gate is near-decorative for metadata-only
  projects; reviewers unable to reconstruct inputs in practice.
- **Cold question:** why must a content-stored case **reject** a supplied input, and what can the gate
  never claim about a replayed input?

## ADR-014 — Client retries and bounded send queue
- **Decision:** retry 429/500/502/503/504/network only; 4 retries, backoff 0.5 s doubling, cap 10 s
  (Retry-After honoured, capped); tracer ships on one thread via a 1000-trace bounded queue, drops + counts
  when full; the agent never blocks.
- **Assumptions:** ingest is idempotent (ADR-009) so retries are safe; 1000 traces is a guess until real
  trace sizes are known (worst case ~5 GB at 5 MB each).
- **Measured so far:** load test measured server ingest only (67.2 req/s), not the client's queue.
- **Would overturn it:** a real agent's trace rate exceeding sustained ingest (queue drops); typical trace
  size making 1000 entries too much memory.
- **Cold question:** why is retrying a POST safe here, and what does the agent see when Ledger is down?

## ADR-015 — Cold-start guard (first 30 scores per project+scorer are low_confidence)
- **Decision:** below 30 earlier scores, a new score is flagged low_confidence with a rationale sentence and
  `details.cold_start`; value never changed; boundary imprecision under concurrency accepted.
- **Assumptions:** 30 is a rule of thumb, explicitly **not measured** for these scorers.
- **Measured so far:** nothing beyond the e2e test asserting the flag.
- **Would overturn it:** L1 final / L3 showing a stable per-project baseline needs a different N.
- **Cold question:** why flag instead of suppress, and why is the count allowed to be off by a few?

## ADR-016 — Case threshold 0.5
- **Decision:** a newly written score strictly below 0.5 (per-scorer overrides) proposes one pending case;
  the threshold is stored on the case; low-confidence scores do propose; never proposed twice.
- **Assumptions:** 0.5 is the midpoint of pass/fail rubrics; nothing measured places it elsewhere.
- **Measured so far:** nothing on real traffic; L3 (κ at the case threshold) not run.
- **Would overturn it:** L3 κ at 0.5 worse than alternatives; real review-queue volume flooding at 0.5.
- **Cold question:** path efficiency is expected/taken; what does a 0.5 threshold mean for it in steps?

## ADR-017 — Dedup default: record signatures, fold nothing
- **Decision:** `LEDGER_DEDUP` off by default; `structural` opt-in.
- **Assumptions:** a false fold (hiding a distinct failure) is worse than a missed fold (one extra click).
- **Measured so far:** L4 structural P 49.3% (kill fired); L4c embedding P 49.0% (kill fired); L4b P 100% on
  synthetic data **with a designer leak**, not evidence for real agents. Dedup is unvalidated on real traces.
- **Would overturn it:** a dedup method reaching P ≥ 90% on a pair set from real traces with labels the
  designer did not see.
- **Cold question:** why did three different root causes share one structural signature in L4?

## ADR-018 — Flake policy: k = 3, majority passes
- **Decision:** 3 attempts per case, 2 must pass; per-run override; early decision; crash = failed attempt;
  unscored = error.
- **Assumptions:** one flake in three must not block (L5b ≤ 5%); a real regression shows on most attempts.
- **Measured so far:** **never exercised**: L5/L5b used a deterministic agent and judge (0/20 by construction).
- **Would overturn it:** L5b on a non-deterministic agent with a real judge above 5% false blocks; L6 showing
  3× does not fit the CI budget.
- **Cold question:** with a judge whose σ_B is 0.305, what is the chance a passing case fails 2 of 3?
  (Answer needs the score distribution, not just σ; say what you would measure.)

## ADR-019 — Exit codes 0 / 1 / 2
- **Decision:** 0 passed (empty suite passes); 1 regressed (any case failed or agent crashed); 2 error (a case
  could not be decided, timeout, API/agent problems); regression outranks error; `diff` exits 0.
- **Assumptions:** CI users want "your change broke it" distinct from "the gate is broken".
- **Measured so far:** L5 exercised 0 and 1 locally (5/5 regressed, baseline passed); never in real CI (L6 not
  run; CI never run).
- **Would overturn it:** real CI use showing exit 2 is so frequent it gets ignored or made advisory.
- **Cold question:** a run has one failed case and one case whose judge was down. Which exit code, and why
  not the other?
