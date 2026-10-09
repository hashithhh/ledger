# BUILD_STATE — Ledger service build (unattended run)

Memory across restarts. Updated after every item. Statuses: TODO · DOING · DONE · BLOCKED · NOT-MEASURED · OWNER.

**Owner override (recorded by the owner):** service build started before the P0 G1 verdict and
ADR-006 exist; scorers stay behind an interface. Vault is read-only for this run.

## Owner decisions (2026-09-30, after S1 + 1.3 + 1.5)
1. ADR-013 stays: content storage off by default. Test projects and the seeded-failure agent opt in; README says so.
2. Workload runner ships with synthetic documents; the owner runs it on real documents for L2.
3. OWNER-REWRITE modules are FROZEN (implementation and tests): `identity.py`, `schema.py`, `api/ingest.py`,
   `queue.py`, `scorers/base.py`; tests `test_identity.py`, `test_trace_schema.py`, `test_ingest.py`,
   `test_queue.py`, `test_scorer_interface.py`. If an item needs a change there: mark it BLOCKED with the exact
   change, continue with the next independent item. The owner rewrites them on a separate branch.
4. All loop rules, non-negotiables and stop conditions from the original prompt still apply.

## Environment (discovered 2026-09-30)
- Windows 11, Git Bash + PowerShell · Python 3.13.5 · uv 0.12.13 · Node 22.16.0 / npm 11.4.2
- Docker Desktop 29.8.1 usable (16 CPU, 7.4 GiB to Docker) · host AMD Ryzen 7 7735HS, 15.3 GB RAM
- Nexus's Postgres container runs on 127.0.0.1:5432 → Ledger never binds 5432 (not touched)
- P0 report: none → scorers built behind the interface

**Last commit:** see `git log -1` · **Blockers:** none · **All build items DONE; owner items remain (O.1-O.5)**

## Checklist

| ID | Item | Status | Notes |
|---|---|---|---|
| S1.1 | Scaffold: pyproject/uv, ruff, pytest, Dockerfile, compose, .env.example, CI, stub README (LICENSE commit #1 already = d931a3b) | DONE | c1837e9; CI never run (no remote), action versions UNVERIFIED |
| D.1 | Copy ADRs 001–008 verbatim to docs/adr (ADR-006 stays pending) | DONE | programmatic verbatim copy + assertion |
| D.2 | docs/results-ledger.md with vault targets/kill thresholds, before any number | DONE | frozen table + append-only Measurements |
| S1.2 | Alembic SQL-first, empty baseline 0001, real-Postgres test harness | DONE | 1e3e328; test DB = container ledger-test-pg on 127.0.0.1:55432 |
| S1.3 | Trace schema + identity `turn_id` (tests first, OWNER-REWRITE) + schema migration | DONE | migration 0002; golden turn_id frozen; metadata-only CHECK |
| S1.4 | POST /v1/traces idempotent + bounded (tests first, OWNER-REWRITE) | DONE | ADR-009; 429 saturation lands with jobs in S1.5; auth core (1.5) built here |
| S1.5 | jobs + worker claims one job, SKIP LOCKED (tests first, OWNER-REWRITE) | DONE | migration 0003; ADR-010 saturation, ADR-011 lease/retry; 429 + counter + /v1/stats |
| S1.6 | Scorer interface (tests first, OWNER-REWRITE) + task-completion scorer (canonical prompt, strict parse) | DONE | migration 0004 scores; prompts byte-identical to probe + render/parse parity tests; ADR-012, ADR-013 |
| S1.7 | GET /v1/turns/{id} + S1 end-to-end test (real Postgres, fake judge) | DONE | project-scoped (other project = 404); scores with rationale + jobs; e2e ingest→claim→score→read |
| S1.8 | `docker compose up` verified | DONE | scripts/compose_smoke.sh RUN locally: healthz 200 → 503 (db stopped) → 200; worker survives db restart (bug found + fixed: it exited 1); compose defaults to programmatic scorers; db healthcheck over TCP |
| 1.3 | Full schema: cases, audit_log (vault list: traces, turns, scores, cases, audit_log, jobs) | DONE | migration 0005; promote needs expected_behaviour, decisions record who/when/why, same-project composite FKs, audit_log append-only trigger; eval-run tables deferred to 4.1 (shape depends on 'run a case') |
| 1.5 | Per-project API keys (high-entropy, SHA-256 at rest, constant-time, label = actor) + admin bootstrap | DONE | `ledger-entrypoint admin` create-project/issue-key/revoke-key/list-keys, audited as reserved actor admin:cli; migration 0006 label charset (no ':'); labels never reused |
| 1.6 | `@trace` client + OTel GenAI adapter (semconv version pinned) | DONE | ledger.client (httpx only; retries, bounded queue, ADR-014); ledger.adapters.otel (OTLP/JSON, stdlib only); semconv = gen-ai registry @main fetched 2026-09-30, release tag UNVERIFIED, gen_ai.tool.call.result + error.type UNVERIFIED; retrieved context via Ledger extension attr; synthetic fixture |
| 1.7 | Nexus adapter (synthetic fixture; never Nexus data) | DONE | ledger.adapters.nexus: read-only SQL over Nexus attribution_runs/retrievals/claims (shapes from Nexus migrations 0007/0008 @ b5ee7f2; Nexus DB never opened); no Nexus change needed. GAP: manifests have no tool calls / sub-agent path → Nexus traces have tool_calls=[] (would need a Nexus change; not done) |
| 1.9 | Scripted-workload runner (synthetic only) | DONE | ledger.workload (agent by URL or module:function; dataset label required; deterministic trace ids; agent errors ingested as turns; non-deterministic re-runs counted as conflicts). workloads/synthetic-helpdesk.json = 208 questions over 8 invented docs, generated by scripts/make_synthetic_workload.py. L2 = OWNER (real docs) |
| 1.10 | Seeded-failure example agent + switchable injected regressions (synthetic) | DONE | ledger.examples.seeded_agent: deterministic, no LLM; unchanged agent 208/208 correct on the synthetic workload; 5 kinds (prompt_change, tool_schema_break, retrieval_degrade, hallucination, path_loop), deterministic rate subset, ground truth in metadata.seeded; callable, env-switched, or HTTP. Its projects opt in to content (ADR-013) |
| 2.1 | Queue hardening: visibility timeout, capped retries, dead-letter, idempotent score writes | DONE | tests/test_queue_hardening.py (8) against the FROZEN queue, no change needed: expired-lease reclaim + stale-worker fencing, 5-attempt cap -> dead with error, backoff 5/10/20/40 s, reap on final attempt, NotScorable -> dead, stale racer cannot double-score, idempotent score writes, failed persist leaves no partial score |
| 2.2 | Four scorers + cold-start guard + config-driven judge + judge≠agent warning | DONE | scorers/judge config/self-preference warning in S1.6; cold-start guard in scoring.py persist step (ADR-015, 30 per project+scorer; value kept, flag + rationale sentence + details.cold_start); S1 e2e now asserts the flag |
| 2.3 | L7 worker-crash harness (kill mid-batch ×100, real Postgres, fake judge) — RUN | DONE | RUN: 0 lost / 0 double-scored over 100 trials, 2000 turns, 98 mid-job kills (PASS vs 0/0). FAKE judge; TerminateProcess on Windows; visibility timeout 2 s. Recorded in results-ledger; per-trial JSON in docs/results/. 4 leftover ledger_l7_* test DBs from earlier smoke runs kept (delete nothing); tests now drop their own |
| 3.1 | Low-score threshold (config + provisional ADR) → candidate cases | DONE | ledger.cases: LEDGER_CASE_THRESHOLD 0.5 + per-scorer overrides (ADR-016); newly written score below it proposes one pending case (idempotent per turn+scorer); low-confidence scores do propose |
| 3.2 | Case snapshot, REQUIRED expected_behaviour (pre-filled from rationale) | DONE | snapshot code landed with 3.1 (ledger.cases.snapshot); 3.2 adds the contract tests: full content only when the project stores it, metadata-only snapshot has no content, draft = failure rationale, final text empty until a reviewer supplies it (DB CHECK from 1.3; API in 3.4) |
| 3.3 | Dedup: structural signature + labelled pair set + L4 real run; embedding challenger if a local model exists | DONE | structural-v1 signature + fold (030daff); L4 RUN (1918cf3 harness): P 49.3%, R 100% on 204 seeded cases -> kill threshold P<70% FIRES (task_completion roots collide). Embedding challenger NOT MEASURED (no local embedding model). Folding default switched OFF (ADR-017) -> OWNER decides |
| 3.4 | Promotion API (list/promote/discard + reason) + audit_log | DONE | vault paths: GET /v1/regressions/pending, GET /v1/regressions?state=, GET /v1/regressions/{id}, POST .../promote {expected_behaviour, reason} (both non-blank), POST .../discard {reason}; decide once (409), 404 across projects; audit row per decision (actor = key label) in the same transaction; GET /v1/audit?subject= (covers 3.6 audit trail) |
| 3.5 | React review queue + component tests | DONE | web/ (Vite 8 + React 19 + TS 7; Vitest 5 + Testing Library): key gate (memory only), pending list, trace view (escaped text; metadata-only notice), decision form (promote needs expected behaviour + reason). 18 component/app tests. Served by the API at /ui/ with strict CSP; Docker node build stage; compose smoke checks /ui/ |
| 3.6 | CLI thin client: ledger run / diff / promote | DONE (run/diff in 4.1-4.3) | ledger pending/show/promote/discard over the HTTP API (httpx only; key from env only; exit 0/2). `run` and `diff` need the eval-run API built in 4.1, so they land there. Vault says `ledger promote <trace_id>`; implemented as promote by case id (a promotion decides a case) |
| 4.1 | Run a case (agent by URL or callable, same scorer, threshold) | DONE | migration 0008 eval_runs/cases/attempts; POST /v1/eval-runs (freezes promoted suite), POST .../results (attempt -> turn scored by the case scorer only, idempotent), GET (verdicts, decided once); ledger.gate pure rules; `ledger run` (agent URL or module:function, --documents, report JSON). Agent crash = failed attempt; metadata-only case = unrunnable -> error (OWNER: ADR-013 x run-a-case) |
| 4.2 | Flake policy (provisional ADR) | DONE | ADR-018: k=3, strict majority (2/3) passes; per-run override (k, min_passes); early decision; crash = fail, unscored = error. Deterministic seeded agent cannot exercise it (L5b caveat) |
| 4.3 | Exit-code contract 0/1/2 | DONE | ADR-019; dead scoring job -> error (exit 2), regression outranks error (exit 1); `ledger diff A B` added (completes 3.6's run/diff) |
| 4.4 | GitHub composite Action (built + linted; no remote) | DONE | action.yml (composite: setup-python, pip install the client from the action path, `ledger run --github`; inputs via env only); ledger.github: ::error per failing case naming it + expected behaviour, ::warning per undecided case, step-summary table, outputs. Linted: check-jsonschema (vendor schemas) + actionlint, both clean; added to CI. Never run on GitHub (no remote); action versions UNVERIFIED |
| 4.5 | L5 injected regressions ×5 kinds — RUN (deterministic/fake judge) | DONE | RUN (4dcb245 harness): 5/5 caught, baseline unchanged agent passed 204/204; deterministic reference judge, simulated reviewer; suite built from the same kinds (caveat recorded) |
| 4.6 | L5b false-block on unchanged agent ×20 — RUN (same caveat) | DONE | RUN: 0/20 (0%); deterministic agent + judge -> 0% by construction, flake policy not exercised; real L5b = owner |
| 4.7 | Load test on real Postgres (throughput, p50/p95, hardware) | DONE | RUN on compose stack: 67.2 req/s (201.5 turns/s), p50 224 / p95 279 ms; scoring 70 jobs/s (1 worker, programmatic); hardware named; README admin bootstrap verified in the process |
| 4.8 | README (corrected wedge, prior-art table, non-goals) | DONE | first paragraph concedes prior art (Langfuse, Braintrust, LangSmith, MLflow, Phoenix, Weave, Opik) and states the corrected claim; prior-art table from the vault (ADR-008) with dedup + judge-reliability rows UNVERIFIED; content opt-in stated; measurements table (only L4, L7 numbers so far); vault non-goals |
| 4.9 | Writeup with measured numbers only | DONE | docs/writeup.md: L7, L4 (kill fired), L5, L5b, load with conditions; L1/L2/L3/L6 NOT MEASURED (owner); bugs found by measurement; limits. README measurements table updated |
| O.1 | L1 final G1 re-run on real judges | OWNER | real judges at scale not run unattended |
| O.2 | L2 ≥200-turn run against live Nexus | OWNER | |
| O.3 | L3 50 blind hand-labels | OWNER | |
| O.4 | L6 real CI wall-clock | OWNER | no remote |
| O.5 | Wire CI workflow into the Nexus repo | OWNER | Nexus not modified |

## Log
- 2026-09-30: started; environment discovered.
- 2026-09-30: S1.1–S1.7 done; 154 tests green on real Postgres.
- 2026-09-30: S1.8 done; S1 slice complete. 159 tests; compose smoke PASS on Docker Desktop 29.8.1.
- 2026-09-30: 1.3, 1.5 done; 209 tests. Paused: usage limit. Resume at 1.6 (@trace client + OTel adapter).
- 2026-09-30: resumed with owner decisions; 1.6, 1.7, 1.9, 1.10 done (Phase 1 complete). Note: the 1.10 commit message says 283 tests; the run showed 282.
- 2026-09-30: 2.1, 2.2, 3.1, 3.2 done; L7 harness committed (a0dcddc), 100-trial run in progress. Note: the 3.1 commit message says 310 tests; the run showed 304.
- 2026-09-30: L7 measured (0659234). 3.3a dedup committed (030daff); its message claims an LF fix to the L7 report writer that did not apply in that commit; applied in the next commit.
- 2026-09-30: 2.3 (L7), 3.1-3.6, 4.1-4.9 done; L4, L5, L5b, load measured. All non-owner items DONE. STOP + final report.

## Overnight run 2026-10-01 (owner prompt "OVERNIGHT RUN — Ledger")
Hard rules: delete nothing; explicit-path commits; never edit probe frozen inputs/script/FROZEN.json, results-ledger targets,
the five OWNER-REWRITE modules + tests, Nexus; never read probe/archive_v1/results/ scores (except A4 aggregate replicate after
the v2 report is committed). LOAD RULE: light work only until local judge 660/660. GROQ_API_KEY lives at User scope; the Bash
tool env lacks it -> run Groq-touching commands via PowerShell with `$env:GROQ_API_KEY = [Environment]::GetEnvironmentVariable('GROQ_API_KEY','User')`.

| ID | Item | Status | Notes |
|---|---|---|---|
| A1 | Conditional freeze pre-checks | DONE | all 5 conditions PASS on gpt-oss-120b (no 20b switch): check exit 0, Groq json_schema HONORED; pre-check stop/stop, completion 123/95; hashes = v1 except config 7eef8084; api 7/308, local 15/660; thresholds 0 commits after 41e6f82 |
| A2 | freeze + commit + local run 660 | DONE | frozen 2026-09-30T20:45:11Z, commit 6e182fb; local 660/660 ok, 20:45:28Z-21:01:17Z (955 s, one round) |
| A3 | Groq run 308 | DONE | 308/308 ok in one round, 21:01:55Z-21:24:00Z (1,347 s), 0 http_error |
| A4 | report + interpretation + v1/v2 replicate | DONE | report: local FIRE (TC σ_B 0.305), Groq AMBER (TC σ_B 0.171); replicate: v1 local also FIRE (TC σ_B 0.291), |Δσ| <= 0.015 |
| A5 | identifier grep + commit report/ledger row | DONE | grep on final calls.jsonl (968 lines): 0 hits for all scrubbed identifiers; markers [NAME] 72, [CITY] 44, [URL] 52, [REDACTED] 38; calls.jsonl NOT committed |
| A6 | ADR-006 Proposed | DONE | docs/adr/006 (vault text kept verbatim on top): (a) local 4B default for groundedness only, no measured task_completion default (local FIRE replicated -> G1 for TC); (b) Groq gpt-oss-120b = measurement instrument only; neither shown to meet L6 |
| B | ADR-013 x run-a-case options memo | DONE | docs/adr/013-run-a-case-tradeoff-options.md (Proposed): A refuse promotion, B reviewer-supplied input (recommended), C client-side inputs; key fact: a metadata-only project with any promoted case can never get a passed run (always error/exit 2) |
| C | L4b redesign (pre-registered) | DONE | L4b test (run once): P 100% R 100% (S1 a=0.3 b=0.6; v1 baseline P 49.0%) -> PASS with the pre-registered designer-leak caveat; folding stays OFF |
| D | L4c embedding challenger | DONE | nomic-embed-text:latest pulled (274,302,450 B per Ollama); L4c test (run once, tau 0.64): P 49.0% R 100% -> KILL (P<70%), no better than structural-v1 |
| E | independent verification (tests, ruff, L7 rerun) | DONE | pytest full suite x2: 413 passed / 0 failed / 0 skipped each (296 s, 291 s; includes the 3 `slow` tests; 1 StarletteDeprecationWarning); no flaky test across 2 runs; ruff check + format clean (99 files); Python type check NOT RUN (no mypy/pyright configured; install needs network); web: tsc --noEmit clean, vitest 18/18 in 5 files, vite build OK; L7 re-run: 0 lost / 0 double-scored (PASS still holds) |
| F1 | blind labelling tool | DONE | src/ledger/labelling.py (`python -m ledger.labelling`), tests/test_labelling.py 4 pass; allow-listed fields only, refuses on scorer fields / scorer output mentioning the ids, seeded shuffled order logged; nothing labelled |
| F2 | L2 Nexus runbook | DONE | docs/runbooks/L2-nexus-run.md; adapter path (workload runner cannot call Nexus without a shim); dry run on seeded agent documented, not yet executed |
| F3 | first push + CI runbook | DONE | docs/runbooks/first-push-and-ci.md; UNVERIFIED action versions listed; L6 recording steps |
| G | OWNER-module review checklists | DONE | section G below; read-only review, no tests written |

## G. Review checklists for the OWNER-REWRITE modules (read-only review, 2026-10-01; no tests written for these)

### identity.py — `turn_id(project, trace_id, turn_index)`
- Invariants to keep: 64 lowercase hex; SHA-256 over domain `ledger/turn_id/v1` + length-prefixed fields (no separator ambiguity); `turn_index` hashed as decimal ASCII; bool rejected as an int; empty/non-str names rejected. **The golden vector must not change**: every stored turn id, idempotent replay and the L7 result depend on it.
- Contract with callers: `api/ingest.py` and `api/eval_runs.py` both call it with the **project name** (not id). Renaming a project would change every future id; verify renames are impossible or the input changes to the project id (that would be a new domain version).
- Pinned by tests/test_identity.py: hex format, determinism, per-field sensitivity, no field ambiguity, UTF-8 hashing, invalid index, empty/non-str names, golden vector.
- MISSING tests: Unicode normalisation (NFC vs NFD of the same name gives different ids; decide and pin); upper bound on `turn_index` (schema allows any int ≥ 0; the trace cap is 200 turns, not 200 as a max index); project-name immutability.

### schema.py — TracePayload / Turn / ToolCall / ToolSpec
- Invariants: `extra="forbid"` everywhere (a client-sent `project` is a 422); `trace_id` charset `[A-Za-z0-9._:-]{1,200}`; 1–200 turns; unique `turn_index`; `canonical_sha256` = sha256 of `model_dump(mode="json")` with sorted keys, compact separators, `ensure_ascii=False` (the idempotency fingerprint).
- Edge cases to check: defaults are included in the dump, so an omitted field and an explicit default hash the same (good; keep it); `arguments`/`result`/`metadata` are `Any`, so `1` vs `1.0` hash differently, and `NaN`/`Infinity` can pass through `json.dumps` (allow_nan) into the fingerprint; no per-field length caps on input/output/context/metadata (only the request body limit, 413).
- Pinned by tests/test_trace_schema.py: minimal payload, defaults, project rejected, unknown fields, trace_id forms, turns bounded, unique/non-negative index, tool call name, tool JSON schema, expected_min_steps, canonical hash key-order stability.
- MISSING tests: NaN/Infinity rejection (or explicit acceptance); int-vs-float in `arguments`; `turn_index` upper bound; deeply nested metadata; Unicode normalisation in the fingerprint.

### api/ingest.py — POST /v1/traces
- Invariants: project from the API key only; one transaction writes trace + turns + jobs; `ON CONFLICT (project_id, trace_id) DO NOTHING` then fingerprint compare → identical payload = replay (same body, `Idempotent-Replay: true`), different payload = 409 and nothing changes; metadata-only projects store no content (DB CHECK too) and get no jobs for content-needing scorers; saturation (ADR-010) refuses only NEW traces with 429 + `Retry-After` and counts the reject; a replay is still answered when saturated.
- Races to check: the saturation check (`backlog()` + fingerprint lookup) runs **before** the write transaction, so concurrent new traces can overshoot `max_pending_jobs` (a soft limit): decide and document; the reject counter must survive the raised 429 (depends on the connection's transaction mode; pinned by `test_saturated_is_429_counts_the_reject_and_writes_nothing`).
- Edge cases: replay after the project's `store_content` flag changed (same fingerprint → replay OK, but the stored rows reflect the old flag); turn order (sorted by index before insert and in the response).
- Pinned by tests/test_ingest.py: create, replay identical, key order, conflict 409, concurrent duplicates → one trace, concurrent conflicting → one wins, 422s write nothing, 401 bad/revoked key, 413, project isolation, one job per turn per scorer, 429 counted, replay when saturated, stats needs a key, metadata-only stores no content.
- MISSING tests: saturation overshoot under concurrency (bound or documented); metadata-only project with an LLM scorer enabled gets **no** LLM job (verify the existing metadata-only test asserts jobs, not just content); flag flip then replay; a 200-turn trace at the exact cap end to end.

### queue.py — claim / complete / fail / dead / reap / enqueue / backlog
- Invariants: claim = `FOR UPDATE SKIP LOCKED`, FIFO by id, only `attempts < max_attempts`, reclaims `running` jobs whose lease is older than the visibility timeout, increments `attempts`; every state change is fenced on (`state='running'`, `locked_by`, `attempts`) and raises `LeaseLost` otherwise; `fail` → queued with backoff `base * 2^(attempts-1)` or dead at the cap; `reap` dead-letters expired final-attempt leases (claim never sees them: disjoint conditions); `enqueue` idempotent on (turn_id, scorer); all time is DB `now()`.
- Races to check: a slow worker whose lease expired and was reclaimed must not write a score (fencing + idempotent score write on turn+scorer+version); reclaimed old jobs jump ahead of new ones (FIFO by id): intended?; `backlog()` counts `running` zombies until `reap` runs, which feeds the ingest saturation decision.
- Pinned by tests/test_queue.py + tests/test_queue_hardening.py: empty claim, lease, FIFO, not-yet-visible, row locked elsewhere, complete needs the lease, concurrent claimers never share, enqueue idempotent, expired lease reclaimed + stale worker fenced, retry cap → dead with error kept, backoff doubling, final-attempt expiry reaped, NotScorable dead-letters immediately, stale worker racing reclaim cannot double-score, idempotent score writes, failing persist leaves no partial score. L7 (100 kill -9 trials) exercised this module: 0 lost / 0 double-scored.
- MISSING tests: `max_attempts = 1`; zero/negative backoff; backlog with zombie leases; reap cadence in the worker loop under a long outage; duplicate turn ids within one `enqueue` call; claim query plan at a large backlog (no index test).

### scorers/base.py — Score / TurnView / NotScorable / Scorer
- Invariants: `Score.value` finite in [0, 1], bool rejected, ints coerced to float; `rationale` a non-empty string ("no bare numbers"); `low_confidence` a bool; `details` dict; TurnView content fields are None for metadata-only projects; `NotScorable` is never retried (dead-lettered at once); every Scorer declares `name`, `version`, `needs_content`.
- Pinned by tests/test_scorer_interface.py: unit-interval values, non-numeric/out-of-range rejected, rationale required, low_confidence bool, registry names unique and job-safe, every scorer declares version + content needs, every scorer returns a Score with a rationale, build only enabled scorers, LLM scorers need a judge, unknown name rejected.
- MISSING tests: `details` must be JSON-serialisable (a bad `details` fails at persist and is retried until dead); `-0.0` accepted as a value; the registry's `NEEDS_CONTENT` map (used by ingest) equals each scorer class's `needs_content`; version change → a new score row, not an overwrite (pinned indirectly by the hardening test; make it explicit).

## FINAL REPORT — overnight run 2026-10-01 (all times UTC unless marked)

### 1. Chunk status
A1 DONE · A2 DONE · A3 DONE · A4 DONE · A5 DONE · A6 DONE · B DONE · C DONE · D DONE · E DONE · F1 DONE · F2 DONE (dry run documented, NOT executed) · F3 DONE · G DONE. No STOP notes.

### 2. Numbers measured tonight (conditions in docs/results-ledger.md rows dated 2026-10-01)
- A1 pre-checks on the frozen config (sha 7eef8084…): `check` exit 0; Groq json_schema HONORED; longest synthetic turn: completion 123 / 95 tokens, finish stop/stop.
- P0 v2 (frozen 2026-09-30T20:45:11Z): **local qwen3-4b FIRE** (TC σ_A 0.000, σ_B 0.305; GR σ_A 0.000, σ_B 0.098); **Groq gpt-oss-120b AMBER** on 7 synthetic turns (TC σ_A 0.048, σ_B 0.171; GR 0.000 / 0.067). Parse failures 0/660, 0/308; truncations 0. Flip rate A/B: local TC 0.000/0.533, GR 0.000/0.200; Groq TC 0.143/0.429, GR 0.000/0.143. Agreement, Claude-labels vs judge, not human: local TC acc 0.933, κ 0.634; GR acc 1.000, κ 1.000 (n=15); Groq acc 1.000 (n=7), κ undefined.
- Local: 660 calls in 955 s; p50 1.20 s; peak whole-GPU 4,678 MiB on RTX 4050 Laptop 6,141 MiB; 328,020 prompt + 46,821 completion tokens. Groq: 308 calls in 1,347 s; p50 0.72 s; 178,988 prompt + 38,676 completion (21,165 reasoning, inside completion; total = prompt + completion); limits 8,000 TPM / 1,000 requests.
- v1 vs v2 local replicate: TC σ_B 0.291 vs 0.305 (both FIRE), GR 0.097 vs 0.098 (both PASS); |Δσ| ≤ 0.015.
- Identifier grep on final calls.jsonl: 0 hits (all scrubbed identifiers); markers [NAME] 72, [CITY] 44, [URL] 52, [REDACTED] 38.
- L4b (test split once): P 100%, R 100% (S1 a=0.3 b=0.6); structural-v1 baseline P 49.0%. PASS with the designer-leak caveat.
- L4c (nomic-embed-text, tau 0.64): P 49.0%, R 100% → kill threshold fires.
- Tests: pytest 413 passed / 0 failed / 0 skipped, twice (296 s, 291 s); no flaky test; ruff clean; web tsc clean, vitest 18/18, build OK.
- L7 re-run: 0 lost / 0 double-scored over 100 trials (401.6 s).

### 3. Judgement calls to overrule
1. A1: after the earlier `check`, I made a comment-only config edit, then re-ran `check` + the pre-check on the final hash before freezing.
2. A3: "12 rounds 5 minutes apart" implemented as 12 consecutive rounds with no progress (never needed: done in one round).
3. Started Docker Desktop for C/E; Nexus's Postgres container restarted by its own restart policy (not touched).
4. L4b design is mine: features, grid, F1 selection, tie rule, and the degenerate guard (R < 50% = FAIL) that I added to the pre-registration.
5. L4c: text = scorer + tool sequence + answer, no nomic task prefix; tau by F1 as pre-registered. That rule collapses to "merge all"; a precision-first rule would have picked tau ≥ 0.85 with R ≤ 31% (FAIL, degenerate) anyway.
6. L4b/L4c targets were appended as a new section at the end of results-ledger.md (the original table is untouched).
7. ADR-006 proposals: (a) local 4B as the default for groundedness only, no measured default for task_completion; (b) Groq = measurement instrument only.
8. ADR-013b: I recommend option B (reviewer-supplied replay input at promotion).
9. The labelling tool treats `task_completed`/`grounded` keys in a turns file as a leak and refuses; it finds scorer output by filename (calls.jsonl, report.json/md, *score*) under the turns file's grandparent directory.
10. F2 dry run not executed (it would add a project to your local compose DB that I could not delete).
11. v1 and v2 differ in global max_tokens (1024 vs 2048); counted as a replicate anyway (0 parse failures in both).

### 4. Unverified
Groq data terms and the paid price; the gpt-oss-120b "80 GB GPU" self-hosting figure; the rate-limit docs URL; whether Groq bills exactly the reported usage; Gemini/any CI action versions (checkout@v4, setup-python@v5, setup-node@v4); CI never run; L6; the local 4B on CPU/smaller GPUs; the L7 re-run's single stderr traceback source; nomic-embed-text size beyond Ollama's report; whether a Nexus endpoint could drive the workload runner.

### 5. What you must do next, in order
1. Read probe/results/report.md; accept/change ADR-006 (local task_completion FIRE → pre-registered G1 for task_completion) and update the vault.
2. Decide ADR-013b (A / B / C).
3. Note L4b is synthetic with a designer leak and L4c fired; folding stays off (ADR-017).
4. Rewrite the five OWNER modules against the G checklists; run the full suite.
5. L3: choose ≥ 50 turns no scorer has seen; label them with `python -m ledger.labelling`.
6. L2: runbook docs/runbooks/L2-nexus-run.md (dry run first).
7. First push + CI + L6: docs/runbooks/first-push-and-ci.md (confirm action versions; private repo first).
8. Consider rotating the Groq key (it appears in the chat transcript).

### 6. Commits tonight (explicit paths only; no remote)
6e182fb probe/FROZEN.json, probe/config.yaml · ba5b2ac docs/adr/013-run-a-case-tradeoff-options.md, BUILD_STATE.md · 897c49a docs/results/l4b-preregistration.md, docs/results-ledger.md, BUILD_STATE.md · 727efa2 docs/runbooks/L2-nexus-run.md, docs/runbooks/first-push-and-ci.md, BUILD_STATE.md · 50cf079 BUILD_STATE.md · aa13d8f src/ledger/labelling.py, tests/test_labelling.py, BUILD_STATE.md · 627be1c src/ledger/bench/l4b.py, src/ledger/bench/l4b_signatures.py, tests/test_l4b_signatures.py · 8eab4ad docs/results/l4b-pairset-train.jsonl, l4b-pairset-test.jsonl, l4b-build.json · 64e4a2c docs/results/l4b-tuning.json · 61f63db docs/results/l4b-test-result.json, docs/results-ledger.md, BUILD_STATE.md · 28e3f5a src/ledger/bench/l4c.py · 8873924 docs/results/l4c-tuning.json · 68bd473 docs/results/l4c-test-result.json, docs/results-ledger.md, BUILD_STATE.md · a5e5a1d probe/results/report.md, probe/results/report.json, docs/results-ledger.md, BUILD_STATE.md · 4fffbbe docs/results/p0-v1-v2-local-replicate.json, docs/results-ledger.md, BUILD_STATE.md · f9a0e93 docs/adr/006-judge-model-choice.md, BUILD_STATE.md · 57d56d8 docs/results/l7-2026-10-01.json, docs/results-ledger.md, BUILD_STATE.md · (this report: BUILD_STATE.md)

### 7. Forbidden files
`git diff --stat 470646d HEAD --` over probe/thresholds.yaml, probe/prompts/, probe/data/turns.jsonl, probe/data/labels.jsonl, probe/LABELING.md, probe/ledger_judge_probe.py, probe/archive_v1/, the five OWNER modules and their six test files: **empty**. docs/results-ledger.md: 12 lines added, 0 deleted. probe/FROZEN.json: created once by `freeze` (6e182fb), not edited after. calls.jsonl not committed.

## Overnight run 2 (2026-10-01, owner prompt "OVERNIGHT RUN 2 — Ledger")
Start commit: e2916c9. Hard rules as run 1, plus: probe/results/ and ADR-006 text are frozen; network only localhost (Ollama)
and api.groq.com; LOAD RULE: while ANY judge run is in progress, light work only (no pytest, no docker).

| ID | Item | Status | Notes |
|---|---|---|---|
| H | paraphrase diagnostics script + exploratory ledger row | DONE | local TC para means 0.767/0.992/0.567, A-groups 30 / identical rationale 0 / identical score 30: same as owner's check; local σ on 7 synthetic: TC σ_B 0.352, GR 0.070 |
| I1 | L1b pre-registration (probe/v3/PREREGISTRATION.md + ledger row) | DONE | prompts (arm0 byte-identical copies; arm1 4 layouts incl. inputs-first + all-caps), thresholds_v3.yaml, make_turns.py (seed l1b-turns-1), L1b row; committed before any v3 call |
| I2 | probe/v3 file set + unit tests | DONE | ledger_judge_probe_v3.py (derived copy; original sha a64fd974 unchanged), config.yaml, data/turns.jsonl (30 l1b-* synthetic turns, disjoint from P0 by id and question text), tests 29 pass; P0 probe tests 111 pass; probe/ is ruff-excluded by repo config |
| I3 | conditional freeze | DONE | all 5 conditions held; frozen 2026-10-01T06:48:02Z, commit df17324 (FROZEN.json; config/turns/prompts committed earlier); Groq json_schema (nullable booleans) HONORED; pre-check 12/12 stop |
| I4 | runs (local arm 0+1, Groq arm 1) + report + ledger row + grep | **STOPPED** | STOP: Claude Code killed the local run (system critically low on memory: 475 MB free of 15.7 GB at 06:51Z) with 95/1,320 local calls recorded (all ok); instructed not to restart it unasked. Resumable: nothing lost, FROZEN unchanged. Groq arm not started; no report; no ledger row |
| I5 | ADR-006a Proposed | **STOPPED** | depends on the L1b result (I4); not drafted |
| J | README + writeup honesty pass | DONE | README: L1 measured (local FIRE TC, Groq AMBER TC, GR PASS both, labels by Claude), L4b (synthetic, designer leak), L4c FAIL, L7 re-run, "What is not shown" section; writeup: same + L1 section, limits corrected. Corrected claim + prior art still first. L1b result to be added after I4 |
| L | ConnectionResetError source | **STOPPED** | heavy work not started under memory pressure; light evidence gathered: the re-run's workers log is empty (0 bytes), so the traceback came from the harness process; hypothesis + ready repro script (scratchpad/repro_reset.py) in the final report; cause UNVERIFIED |

## FINAL REPORT — overnight run 2 (2026-10-01)

### Chunk status
H DONE · I1 DONE · I2 DONE · I3 DONE · **I4 STOPPED** (local run killed by Claude Code for low system memory at 95/1,320 calls; not restarted, as instructed by the harness) · **I5 STOPPED** (needs I4) · J DONE · **L STOPPED** (heavy; not started under memory pressure; light evidence only).

### Numbers measured (conditions in docs/results-ledger.md where a row exists)
- H (exploratory, verdict unchanged; ledger row): local task_completion mean per variant canonical 0.833, para1 0.767, para2 0.992, para3 0.567 (gap 0.425); 7 synthetic turns 1.000 / 0.857 / 1.000 / 0.429 (gap 0.571); 8 owner-usage 0.688 / 0.688 / 0.984 / 0.688 (gap 0.296); Groq TC 0.979 / 0.786 / 1.000 / 0.839 (gap 0.214); groundedness gaps local 0.067, Groq 0.071. Condition-A groups: local 30, identical rationale 0, identical score 30; Groq 14 / 0 / 13. Local σ on the 7 synthetic turns: TC σ_A 0.000, σ_B 0.352; GR 0.000 / 0.070. Matches the owner's check exactly.
- I2: 30 fresh turns (seed l1b-turns-1), all synthetic, ids l1b-*, 0 id overlap and 0 question-text overlap with the 15 P0 turns; behaviour mix (recomputed, not stored): retrieval_degrade 8, tool_schema_break 8, none 6, path_loop 4, prompt_change 3, hallucination 1. v3 unit tests 29 pass; P0 probe tests 111 pass (original script sha a64fd974 unchanged).
- I3 check (2026-10-01 ~06:4xZ): local 200/stop, cold load 68.6 s, JSON mode honoured (JSON only), GPU +3,784 MiB; Groq 200/stop 0.73 s, json_schema with nullable booleans HONORED, headers 8,000 tokens/min, 1,000 requests, 999 remaining after the first call. Pre-check on the longest fresh turn (l1b-points-rate-4, 3,323 chars): 12/12 finish stop; local prompts 677–818 tokens, completions 47–87; Groq prompts 945–1,007, completions 158–219 (101–158 reasoning). Frozen 2026-10-01T06:48:02Z (df17324).
- I4: 95/1,320 local calls recorded (51 tc_original, 44 tc_decomposed), all status ok, 06:48:33Z–06:51:25Z. **No σ or verdict is computed or claimed from a partial run.**
- L: the L7 re-run's workers log (ledger_l7_4615bb55e5-workers.log) is 0 bytes.

### Judgement calls to overrule
1. With the specified five fields, "off-topic" (0.0) vs "misses a part / vague" (0.5) is decided by code as: 0.0 iff not addresses_every_part AND not directly_usable (or claims_action_not_taken); states_so_clearly = true gives 1.0 even if other checks are false; states_so_clearly = false falls through.
2. Arm 1 elicits no rationale or low_confidence (recorded as false, not used); the score's rationale is generated from the checks.
3. The layout gap uses para1..para3 only (not the canonical mean, which is reported); a missing gap blocks PASS.
4. One verdict per (judge, arm); no judge-level combination across arms.
5. You pre-registered only the FIRE consequence; the AMBER ("provisional default until L3") and PASS branches, and "INVALID treated as FIRE", are mine.
6. Turn behaviours are assigned by hash, so the mix is uneven (one hallucination turn); the behaviour is not stored in the turns file.
7. Groq: nullable booleans as JSON-schema type arrays (accepted by `check`); the 900/day cap is enforced in my wrapper by counting attempts per UTC day.
8. probe/ is excluded from ruff by the repo config; v3 follows the original script's style (long lines) rather than the repo's lint.
9. README/writeup: L1b is stated as "not measured yet"; no Docker or other process was stopped to free memory.

### Unverified
Groq's request window (999 remaining despite ~316 calls on 2026-09-30); Groq data terms and paid price; how much of tonight's memory pressure came from Docker Desktop (WSL2), Ollama, or other processes; the ConnectionResetError source (hypothesis below).

**L hypothesis (UNVERIFIED):** in the L7 harness the fake judge is a `ThreadingHTTPServer` in the harness process; when a worker is killed (TerminateProcess) while the server is in its 50–150 ms reply delay, the server's `wfile.write` hits a reset socket and `socketserver.handle_error` prints the "----" / ConnectionResetError traceback to the harness's stderr. Supporting evidence: the workers' log is empty, and the traceback was followed by a dashed line (socketserver's format). Harmless to the measurement if true (the job is reclaimed; 0 lost / 0 double-scored). Repro ready: `.venv/Scripts/python.exe <scratchpad>/repro_reset.py` (5 control + 5 killed-client trials, counts tracebacks only; owner modules untouched). Not run.

### What you must do next, in order
1. Free memory (475 MB was free at 06:51Z): e.g. quit Docker Desktop if not needed (it was started for run 1), and other large apps.
2. Resume L1b (resumable, frozen inputs unchanged; nothing to delete): from `probe/v3/`: `../.venv/Scripts/python.exe ledger_judge_probe_v3.py run --judge local` (1,225 local calls left, ~37 min), then with GROQ_API_KEY in the environment `... run --judge api` (660 calls, about 6–7/min at ~1,160 tokens per call, so ≈ 1.5–2 h), then `... report`.
3. Then: print the v3 report, append the L1b results row, identifier grep on probe/v3/results/calls.jsonl, draft ADR-006a from the pre-registered decision rule (or ask me to).
4. Run the L repro when memory allows, or ask me to.
5. Earlier items still open: accept/change ADR-006 and ADR-013b; L2, L3, L6; the OWNER-module rewrites.

### 2026-10-01 07:16Z — L1b resume request: STOP (memory below the owner's 3 GB threshold)
Free physical memory 1,419 MB (1,197 MB a minute later) of 15,677 MB. Largest private-memory consumers: vmmem 4,104 MB
(Hyper-V utility VM, consistent with Docker Desktop's WSL2 backend), vmmemWSL 1,565 MB, claude 799 + 487 MB,
mysqld 586 MB, explorer 458 MB, MsMpEng 448 MB, dwm 438 MB. Ollama is idle (78 MB; model not loaded).
Run NOT started; probe/v3 state unchanged (95/1,320 local calls, FROZEN df17324). No other process was stopped.

## Overnight run 3 (2026-10-01, owner prompt "OVERNIGHT RUN 3 — Ledger")
Start commit: 1f9a02f. Owner decisions 2026-10-01: ADR-006 ACCEPTED as drafted; ADR-013b = OPTION B (accepted).
MEMORY RULE: report free memory + top consumers before any heavy step; < 3 GB free -> no Docker/pytest/judge run;
during a judge run poll every 5 min, < 1 GB -> stop the run cleanly + STOP note. LOAD RULE as before.

| ID | Item | Status | Notes |
|---|---|---|---|
| D0 | Record owner decisions (status lines only: ADR-006, ADR-013b) | DONE | ADR-006: vault-copy status line + draft heading -> Accepted; ADR-013b status -> Accepted: option B; docs/adr/README.md ADR-006 status cells |
| A1 | Resume L1b local run | **STOP** | 07:21:49Z free physical 451 MB of 15,677 (< 3 GB); top private: vmmem 4,104 MB, vmmemWSL 1,598, claude 787 + 472, mysqld 586, explorer 458, MsMpEng 429. Not started; will re-check memory before any heavy step |
| A2 | Groq arm 1 | BLOCKED | needs A1 |
| A3 | report + interpretation | BLOCKED | needs A1/A2 |
| A4 | L1b results row + identifier grep | BLOCKED | needs A3 |
| A5 | ADR-006a Proposed | BLOCKED | the pre-registered decision rule needs the local arm-1 verdict |
| B1 | ADR-013b option B implementation + tests | DOING | code + tests WRITTEN and ruff-clean, NOT RUN (free memory 296-451 MB < 3 GB): migration 0009, regressions.py (metadata-only requires input -> 409 replay_input_required; content-stored REJECTS input -> 409 replay_input_not_allowed; audit = sha256 + flag), eval_runs.py COALESCE(snapshot->>'input', replay_input), cli promote --input, web DecisionForm/api/types/App; tests/test_replay_input.py (new), web DecisionFormReplay.test.tsx (new); EDITED existing non-owner test tests/test_eval_runs.py (legacy unrunnable case now made via SQL) |
| B2 | L5c pre-registration, run, measurement | DOING | pre-registration + harness committed (prediction 1/5: only path_loop visible in metadata; 0/20 false blocks); run blocked by memory |
| B3 | README claims per L5c | BLOCKED | L5c not measured; README claims nothing new |
| C | bug hunt: new review tests for the five OWNER modules | DOING | 5 NEW files written (tests/test_review_{identity,schema,ingest,queue,scorer_base}.py), ruff-clean, NOT RUN (memory < 3 GB); hypothesis not installed -> seeded random loop (seed 20261001); no existing test file edited |
| D | scripts/owner_check.py | DONE | static checks only (pins parsed for all 11 test files; usage exit 2); not run end-to-end yet (pytest blocked by memory). Usage lines in section D below |

### D. Owner loop: scripts/owner_check.py (one line per module)
Set `LEDGER_TEST_DATABASE_URL=postgresql://ledger:ledger-test@127.0.0.1:55432/ledger_test` (`docker start ledger-test-pg`) first.
- identity: `.venv/Scripts/python.exe scripts/owner_check.py identity` (tests/test_identity.py + tests/test_review_identity.py)
- schema: `.venv/Scripts/python.exe scripts/owner_check.py schema` (tests/test_trace_schema.py + tests/test_review_schema.py)
- ingest: `.venv/Scripts/python.exe scripts/owner_check.py ingest` (tests/test_ingest.py + tests/test_review_ingest.py)
- queue: `.venv/Scripts/python.exe scripts/owner_check.py queue` (tests/test_queue.py + tests/test_queue_hardening.py + tests/test_review_queue.py)
- scorer_base: `.venv/Scripts/python.exe scripts/owner_check.py scorer_base` (tests/test_scorer_interface.py + tests/test_review_scorer_base.py)
- everything: `.venv/Scripts/python.exe scripts/owner_check.py all`; exit code 0 only if every selected test passed.

### 2026-10-01 07:50Z — RESUME request: STOPPED at the memory gate (Step 0)
Measures: FreePhysicalMemory (Win32_OperatingSystem, the measure every earlier 3 GB check used) = 332 MB of 15,677;
Available MBytes (perf counter: free + standby + zeroed) = 348 MB. Docker Desktop is running: vmmem 4,104 MB private,
vmmemWSL 1,605 MB, Docker Desktop + com.docker.* processes ~650 MB. Other top private: claude 820 + 442, mysqld 586,
MsMpEng 521, chrome 460, explorer 388. Per the owner's Step 0: no kill attempted, no run started, background memory
poller stopped. Owner action: quit Docker Desktop, run `wsl --shutdown`, then re-issue the resume.

| Chunk | Status | Evidence |
|---|---|---|
| D0 owner decisions (status lines) | DONE (no run needed) | 15c0323 |
| A1-A5 L1b resume, Groq, report, row, ADR-006a | BLOCKED (memory; Docker running) | probe/v3 unchanged: 95/1,320 local calls, FROZEN df17324 |
| B1 replay input (code + tests) | WRITTEN-NOT-RUN | d8a3aee; ruff clean only |
| B2 L5c pre-registration + harness | WRITTEN-NOT-RUN | 617ff84 (prediction 1/5, 0/20 committed before any run) |
| B3 README per L5c | BLOCKED | L5c not run |
| C review tests (5 new files) | WRITTEN-NOT-RUN | 6a97987; ruff clean, parse only |
| D owner_check.py | WRITTEN-NOT-RUN end to end | d516dae; static checks only (pins parsed for 11 files, usage exit 2) |
| ConnectionResetError repro | NOT RUN | needs a run window with no judge running and Docker-backed L7 harness only if needed |

### 2026-10-01 07:56Z — resume re-check: STOPPED again
FreePhysicalMemory 168 MB, Available 192 MB. Docker Desktop (PIDs 182332, 184336, 184796, 185172), com.docker.backend/build, vmmem (23716, 4,104 MB) and vmmemWSL (185776, 1,601 MB) are STILL running, same PIDs as at 07:50Z. Nothing started.

### 2026-10-01 08:06Z — resume re-check #2: STOPPED
Free 379 MB, Available 228 MB. Still running, same PIDs, started 2026-10-01 02:33 IST: Docker Desktop.exe x4 + com.docker.backend x2 (session 1, user hashithhh); vmmemWSL 185776 (1,602 MB); vmmem 23716 (4,104 MB, started 01:58 IST). `wsl -l -v`: docker-desktop Running, Ubuntu Stopped. Nothing started.

## Overnight plan (2026-10-01 19:3xZ → 22:0xZ, = 2026-10-02 01:0x–03:3x IST; owner prompts "Fresh session…", "OVERNIGHT PLAN", restart resume)
Rules as before, plus: never change system power settings; never start Docker until both judge runs are finished;
never hand-edit calls.jsonl. Times UTC.

| ID | Item | Status | Evidence |
|---|---|---|---|
| S0 | Memory gate 19:3xZ | PASS | available 3,227 MB / free 3,248 MB; no Docker; vmmem 41556 (642 MB, parent vmwp.exe; owner needs elevation: UNVERIFIED); both WSL distros Stopped |
| P1-local | L1b local arms 0+1 (1,320 calls) | **DOING** | 19:39Z resume (watchdog 1 GB, probe/.venv; the repo-root .venv has no numpy, first launch failed at import, 0 rows written); measured **1.8–2.2 calls/min** (p50 latency 25–31 s vs 1.0 s on 2026-10-01 06:48Z; same 47 completion tokens; 2.2 vs 56.6 tok/s). GPU held at P8 / 210 MHz / ~5.8 W, throttle reasons 0x24 (SW power cap + SW thermal) at 36–37 °C; model fully in VRAM. Owner switched Windows to Best performance at ~20:00Z: no change by 20:11Z. Cause UNVERIFIED. Killed by a PC restart at ~20:19Z with **177 local rows** (89 arm 0, 88 arm 1, all ok) |
| E | Honesty pass README/writeup | DONE | 25564b7 |
| F | Nexus adapter tool-call gap note | DONE | 0688608 (its message claims a writeup edit that only landed in 1287ebd) + 1287ebd; `docs/notes/nexus-tool-call-gap.md` |
| G | CI dry run (lint steps only) + runbook fix | DONE (lint run; pytest/web/compose jobs NOT run) | 8ca9e92 |
| H | ADR review checklist | DONE | 7ce3231; `docs/review/adr-review-checklist.md` |

### 2026-10-01 20:2xZ restart resume (= 2026-10-02 01:5x IST)
- Step 0: free 3,970 MB, available 3,967 MB; no Docker; vmmem 24992 (638 MB, started 01:53:20 IST); WSL distros
  Stopped; GPU idle before the run: P5, 810 MHz, 5.74 W, power.limit N/A, throttle 0x01 (idle).
- calls.jsonl integrity (read-only): 177 rows, 0 unparseable, ends with newline, 0 duplicate keys, all ok
  (local tc_original 89, tc_decomposed 88), last row 2026-10-01T20:19:13Z.
- Local arms resumed 20:24:59Z under the 1 GB watchdog (probe/.venv). Not re-frozen. Waiter re-armed every ≤105 min.
- 20:46:43Z **local arms DONE**: tc_original 660/660 ok, tc_decomposed 660/660 ok, 0 http_error, 0 parse failures,
  0 duplicate keys; resume segment 20:24:59–20:46:43Z at 54.5 calls/min (GPU back at P0/2,535 MHz after the restart).
- 20:47:11Z Groq arm 1 started via a scratchpad pacing wrapper (2 s gap, 60 s token window < 7,600, ≤ 900 requests/UTC
  day; frozen script untouched). Stops: 4× HTTP 400 `json_validate_failed` (model emitted a wrong key; owner rule:
  count as parse failure, one identical-prompt retry per key), 1× HTTP 429 after 4 attempts at 21:34:09Z (limit type
  UNVERIFIED: message truncated; a 1-token probe at ~21:35Z returned 200, 737 requests left). One resume at 21:35:46Z.
- 21:3xZ **STOP (resume loop)**: Claude Code killed the background resume loop for low system memory; the runner it
  had launched kept running (266/660 api ok at 21:35:50Z). Per the harness, the loop is not restarted unasked; when the
  current segment ends at the next 400, the Groq arm stays incomplete until the owner asks to resume.

### Queued A–G (owner prompt "QUEUED INSTRUCTIONS", applied after the Groq arm ended) — status 21:5xZ
| ID | Item | Status | Evidence |
|---|---|---|---|
| Groq arm 1 | 660 calls | **STOPPED / INCOMPLETE** | 267/660 ok; 6 http_error: 4× HTTP 400 json_validate_failed (3 para2, 1 canonical; each key's one retry → ok), 2× HTTP 429 after 4 attempts on l1b-return-label-4 (limit type UNVERIFIED); resume loop killed by Claude Code for low memory; not resumed unasked |
| A | Groq tooling + proof | DONE | 6387967; probe/v3/tests/test_groq_pacer.py 9 pass, test_v3.py 29 pass; frozen script sha256 d5394f081e9a… unchanged; tools not in FROZEN.json |
| B | L1b report + decision + row | DONE | 7df0116; frozen `report` refuses (incomplete run) → frozen script's own functions + independent recompute, identical: local ARM 1 PASS (σ_A 0.000, σ_B 0.041, gap 0.017), ARM 0 AMBER (0.014 / 0.148 / 0.183); §7 → "the decomposed scorer ships as the task_completion default on the local 4B, measured sigma published"; Groq comparator: no verdict; exploratory per-kind means + r 0.829 re-derived identical; identifier grep 0 hits (owner's own list unavailable: UNVERIFIED) |
| C | ADR-006a | DONE (PROPOSED) | c718602 |
| D | Honesty pass #2 | DONE | 60ced66 |
| E | ConnectionResetError repro | DONE: VERIFIED (mechanism) | 6070a0f; 5/5 killed-client trials vs 0/5 control |
| F | Phase 2 (Docker: pytest incl. B1 + C, eval_runs diff, owner_check, L5c, C findings) | **BLOCKED (memory)** | 21:53:12Z available 2,933 MB < 3 GB; top private: vmmem 115800 4,104 MB (no Docker running, WSL distros Stopped; which VM UNVERIFIED), MsMpEng 598, claude 724+340+187. Re-check before each Docker item |
| G | Report | interim (this table); final report at H8 | |

## FINAL REPORT — overnight plan + NIGHT PLAN II (2026-10-01 ~22:05Z = 2026-10-02 ~03:35 IST)

### Chunk table
| Chunk | Status | Evidence |
|---|---|---|
| E honesty pass #1 | DONE | 25564b7 |
| F Nexus tool-call gap note | DONE | 0688608 + 1287ebd |
| G CI dry run (lint steps) + runbook fix | DONE (lint run; pytest/web/compose CI jobs not run in G) | 8ca9e92 |
| H ADR review checklist | DONE | 7ce3231 |
| Phase 1: local arms 0 + 1 | **DONE** | 1,320/1,320 ok, 0 http_error, 0 parse failures, 0 duplicate keys |
| Phase 1: Groq arm 1 | **STOPPED / INCOMPLETE** | 267/660 ok; 4× HTTP 400 json_validate_failed (each retried once → ok), 2× HTTP 429 (limit type UNVERIFIED); resume loop killed by Claude Code (low memory); not resumed unasked |
| A Groq tooling + proof | DONE | 6387967; 9 proof tests pass; v3 tests 29 pass |
| B L1b decision + ledger row | DONE | 7df0116 |
| C ADR-006a | DONE (PROPOSED) | c718602 |
| D honesty pass #2 | DONE | 60ced66 |
| E (queued) ConnectionResetError repro | DONE: VERIFIED (mechanism) | 6070a0f + ledger row (this commit) |
| F Phase 2: pytest incl. B1 + C, test_eval_runs diff, owner_check, L5c, C findings file, quit Docker | **BLOCKED (memory)** | available 2,933 MB (21:53Z), 2,746 (21:56Z), 1,980 (22:02Z) < 3 GB; Docker never started |
| B1 replay input | WRITTEN-NOT-RUN (Python/API); **web part RUN: pass** | d8a3aee; Vitest 21/21 incl. DecisionFormReplay (H4) |
| B2 / L5c | WRITTEN-NOT-RUN | 617ff84 (prediction 1/5, 0/20) |
| B3 README per L5c | BLOCKED | L5c not run |
| C review tests (5 files) | WRITTEN-NOT-RUN; **no findings exist** | 6a97987 |
| D owner_check.py | WRITTEN-NOT-RUN end to end | d516dae |
| H1 publish-readiness scan | DONE | 50d9e2b |
| H2 compose smoke for real | **BLOCKED (memory; Docker)** | — |
| H3 non-owner coverage hardening | **BLOCKED (memory; Docker/pytest)** | — |
| H4 web tests | DONE (run, passing) | tsc --noEmit clean; Vitest 6 files / 21 tests pass (41 s) |
| H5 ADR-vs-code drift | DONE | 93208c3 (1 drift: ADR-019 exit-2 text predates ADR-013b) |
| H6 owner contract sheets | DONE | cb59999 |
| H7 L3/L2 dry runs | DONE (no labels; compose dry run not executed) | e954950 |
| H8 final full-suite re-run | **BLOCKED (memory)** | — |

### Bugs fixed in non-owner modules
None (H3 blocked; no code change tonight).

### FINDINGS for owner modules
None yet: the C review tests have not been run (Phase 2 blocked). ADR-vs-code drift (H5) is in non-owner text.

### Changed outside the plan / judgement calls to overrule
1. The Groq arm ran through a pacing wrapper (`probe/v3/tools/run_groq.py`), not the bare frozen runner; segments
   1–4 ran without its double-400 plan filter (it skipped 0 keys whenever present).
2. HTTP 400 handling before the owner's correction: one resume per failing key, stop on a second (none occurred).
3. After the first HTTP 429 I sent one 1-token diagnostic request (outside calls.jsonl) and resumed once; the
   second 429 ended the arm.
4. The frozen `report` refuses an incomplete run, so B used the frozen script's own metric functions plus an
   independent recompute; no `probe/v3/results/report.md` was written.
5. ADR-006a follows the §7 PASS branch wording ("ships as the default"), not "provisional"; the owner may restrict it.
6. Identifier grep used generic patterns + visible owner identifiers; the owner's own scrub list is not in the repo.
7. Ledger row added for the repro (resolves the L7 re-run's UNVERIFIED source).

### VAULT SYNC (verified numbers and statuses only)
- L1b (P0 v3, frozen 2026-10-01T06:48:02Z, df17324): local qwen3-4b ARM 1 decomposed **PASS** σ_A 0.000 / σ_B 0.041 /
  gap 0.017, 0/660 parse failures; ARM 0 original **AMBER** σ_A 0.014 / σ_B 0.148 / gap 0.183, 0/660. §7: "the decomposed
  scorer ships as the task_completion default on the local 4B, measured sigma published." Groq ARM 1: incomplete
  267/660, no verdict; HTTP 400 schema rejections 4/267 first attempt, 0 after retry. Caveats: 30 synthetic templated
  turns, no labels, σ = noise not correctness, PASS weak evidence (§9). Exploratory: per-kind ARM 1 means none 0.95,
  retrieval_degrade 0.00, prompt_change 0.27, hallucination 1.00 (n 1), tool_schema_break 0.99, path_loop 1.00; r 0.829.
- ADR-006a: PROPOSED (owner decides). ADR-006, ADR-013b: Accepted (unchanged).
- L7 re-run stderr traceback: VERIFIED as the fake judge server's reset on a killed client (5/5 vs 0/5).
- Web: tsc clean; Vitest 21/21.
- Publish scan: 0 secrets in tree or history; author email in all 103 commits; .gitignore gaps listed.
- NOT run tonight: pytest (any), B1 API tests, C review tests, owner_check, L5c, compose smoke, coverage.

### Still owner-only
Five OWNER-REWRITE modules · L3 blind labels · L2 Nexus run · L6 / first push · Nexus wiring.

### WHAT ONLY THE OWNER CAN DO NEXT (priority order)
1. **Rotate the Groq API key now.**
2. Free memory (vmmem 4,104 MB private with no Docker running) and re-issue Phase 2: pytest incl. B1 + C,
   owner_check, L5c, compose smoke, coverage.
3. Decide ADR-006a (accept as written, accept as provisional-until-L3, or reject).
4. Decide whether to finish the Groq comparator (393 calls left; a 429 limit of unknown type stopped it).
5. Rewrite the five OWNER modules against docs/review/owner-rewrite-contract-sheets.md, then run owner_check.
6. L3: label ≥ 50 unseen real turns with `python -m ledger.labelling`.
7. L2 per docs/runbooks/L2-nexus-run.md (decide on the tool-call gap note first).
8. Before the first push: author email decision, .gitignore additions, pyproject description overclaim, step 0.3
   identifier scan; then L6.

## PHASE 2 RE-ISSUE (2026-10-02 04:24–04:49Z = 09:54–10:19 IST)
| Step | Status | Evidence |
|---|---|---|
| 0 gate | 1st check FAIL (available 1,011 MB, 04:24Z; vmmem 4,104 MB private); owner freed WSL (vmmem gone) → 2,311 MB; with owner authorisation I stopped OneDrive (graceful /shutdown), ChatGPT Classic, WhatsApp, Microsoft Teams, Radeon Software, Phone Link (the last two and WhatsApp auto-restarted); MySQL80 NOT stopped (needs admin). Owner chose rule option 2 (3 GB before Docker, 1 GB floor while Docker runs) and then option C (accept 2,943 MB pre-Docker) | readings 2,982 / 2,814 / 3,011 / 2,858 / 2,943 / 2,950 MB |
| Docker start | started 04:45:44Z; daemon up in ~5 s (29.8.1); Nexus `research-platform-postgres-1` auto-started by its restart policy (not touched) | |
| 1 GB floor | **FAIL**: available 304 MB right after start, 449 MB at 04:48:02Z (vmmemWSL 1,957 MB + Docker Desktop/backend ≈ 780 MB) | |
| Action | Docker Desktop quit (`docker desktop stop`) and `wsl --shutdown` at ~04:48Z → available 3,293 MB at 04:48:41Z | |
| 1 date labels | DONE | clock times verified as real UTC against git (+05:30) timestamps; 5 labels fixed (mixed IST date + UTC time) |
| 2–8 (pytest incl. B1+C, test_eval_runs diff, owner_check, L5c, compose smoke, coverage, collate, final suite) | **BLOCKED (memory)** | Docker + WSL need ≈ 2.7 GB; this machine has ≈ 3 GB available with the owner's apps running |

### PHASE 2 completed after owner grant of full rights (2026-10-02 04:52–05:26Z = 10:22–10:56 IST)
Owner: "you have all rights … complete work". Memory measures taken: Chrome closed; `%UserProfile%\.wslconfig`
created (`[wsl2] memory=2GB, swap=4GB`; still in place, remove to restore defaults); working floor 600 MB with the
VM capped (owner rule option 2 replaced by this cap). Lowest reading during the work: 453 MB (05:06Z, during L5c's
tail; L5c not stopped: one-shot measurement, VM capped). Radeon Software and WhatsApp were closed again (they relaunch).

| Step | Status | Evidence |
|---|---|---|
| 2 full pytest | **RUN: 15 failed / 503 passed / 0 skipped** (322.9 s) | all 15 failures in C review tests; B1 `test_replay_input.py` (10) and `test_eval_runs.py` pass |
| test_eval_runs diff (d8a3aee) | explained | old setup (promote metadata-only case without input) is now a 409 under ADR-013b; test asserts the 409, creates the legacy pre-0009 state via SQL, keeps the original unrunnable → error assertions; passes |
| Non-owner bug fixed | DONE | 84531c9: tool_call_correctness raised on unknown schema type / unresolvable or dangling $ref (3 C cases) |
| 3 owner_check | **RUN** (exit 1, 43 s) | identity PASS 29/29 · schema FAIL 25/34 · ingest FAIL 42/45 · queue PASS 23/23 · scorer_base PASS 65/65; all frozen owner tests pass |
| 4 L5c | **RUN once**: L5c 1/5 caught → FAIL (kill fires); L5c-b 0/20 → PASS; both = prediction | 4f0cd1b; docs/results/l5c-2026-10-02.json; 153.5 s |
| B3 README per L5c | DONE | 4f0cd1b |
| 5 compose smoke | **RUN: PASS** + live ingest→score→case | 68a666d; `docker compose stop` (volume kept); project `smoke-e2e-20261002` + 2 keys left in the compose DB |
| 6 coverage | **RUN**: 82% total (3,127 stmts / 557 missed); owner modules 100% | pytest-cov 7.1.0 + coverage 7.16.2 installed into .venv only (pyproject/uv.lock unchanged) |
| 6 new non-owner tests | DONE | fa8c000 judge client errors (15; judge.py 83→97%), e20c3f7 worker lease-lost + main (5) — no bug found |
| 7 C findings collated | DONE | bb96051 docs/review/c-review-findings.md |
| 8 final suite | **RUN: 12 failed / 530 passed / 0 skipped** (329.7 s) | the 12 = owner C findings (schema 9, ingest-auth policy 3) |
| Docker / WSL | quit; `wsl --shutdown` done | available 3,164 MB at 05:25:57Z |

## RUN 4 (owner prompt "Role and context … unblocks the first push"), 2026-10-02 06:55Z– (12:25 IST–)
Start: available 1,325 MB; working tree had the owner's .gitignore + pyproject edits; stale `.git/index.lock`
(0 bytes, 06:52Z) removed after confirming no git process; untracked `Claude outputs/` (owner's) left alone.

| Task | Status | Evidence |
|---|---|---|
| 1 hygiene commit | DONE | fc01ec1 (owner's edits as-is; no tracked file newly ignored; history/authorship untouched) |
| 2 CI reference: web | **DONE (run)** | `tsc --noEmit` clean; Vitest **6 files / 21 tests passed** (11.2 s); `vite build` OK (227.30 kB JS, 71.14 kB gzip); `npm ci` not re-run (existing node_modules) |
| 2 CI reference: `pytest -m "not slow"` | **BLOCKED (memory)** | available 683 → 1,020 → 438 MB; a 4,104 MB Hyper-V VM (`vmmem` 423804, started 12:11:36 IST, 49 s after the Claude desktop app; survives `wsl --shutdown`, so not WSL; owner UNVERIFIED without admin) + WhatsApp web views ~1.26 GB. Docker (capped VM + Desktop ≈ 2.7 GB) not started. No L6 pytest reference recorded yet |
| 3 action versions | DONE (verified, unchanged) | 413cf80; all tags exist; node20 majors vs v7 (node24) latest; Node 20 retired on runners 2026-09-23 (GitHub changelog); bump to @v7 recommended, not applied |
| 4 Groq diagnosis | DONE: **stopped, no call made** | the 429 = TPD 200K (Groq docs: gpt-oss-120b 30 RPM / 1K RPD / 8K TPM / 200K TPD); uncached tokens used 203,071 of 246,591 (43,520 cached); RPD/TPM headers had headroom; 393 calls need ≈ 299K uncached → ≥ 2 days, ≤ ~262/day; window type (rolling vs fixed) UNVERIFIED. Still 267/660, incomplete |
| 5 ADR-006a provisional-until-L3 + Nexus brief | DONE | 4602078 (ADR stays PROPOSED); docs/notes/nexus-gap-decision-brief.md |
| 6 records | DONE (this entry + ledger row) | |

## RUN 5 (owner prompt "Ledger, run 5: high-workload session"), 2026-10-02 17:33Z– (23:03 IST–)
Rules: owner-module fixes only on branch `draft/owner-fixes` (never merged); no push; no history rewrite on main;
no ADR accepted; Docker one step at a time with RAM reported; no time estimates.

### Task 1 — baseline (17:33–17:47Z)
- RAM at start: available 30 MB, free physical 131 MB of 15,677 MB; re-samples 10 / 414 / 434 MB; commit charge
  34,037 / 42,455 MB. Top private: `vmmem` 419480 **4,104 MB** (Hyper-V VM; parent `vmwp.exe` 479784, started
  22:56:22 IST; both WSL distros Stopped, so not WSL; owner UNVERIFIED without admin; not touched), claude
  749/550/519, ChatGPT Classic 598, mysqld 583, MsMpEng 549, explorer 524, dwm 523, chrome 499.
  `%UserProfile%\.wslconfig` still `memory=2GB, swap=4GB`.
- `git status`: clean except the owner's untracked `Claude outputs/`. **Stale `.git/index.lock`** (0 bytes,
  22:56:55 IST): no git process running (checked), removed; git works.
- **Docker NOT started** (available ≤ 434 MB; Docker + capped VM needs ≈ 2.7 GB). Instead the test database is a
  **native PostgreSQL 16.2** (mingw x86_64 build from the `pgserver` 0.1.4 wheel, installed in a scratchpad venv,
  not in the repo or `.venv`), `initdb --locale=C -E UTF8`, 127.0.0.1:55433, fsync/synchronous_commit/
  full_page_writes off, shared_buffers 16 MB. **Caveat:** CI uses `postgres:16-alpine` on Linux; counts should
  match, timings are not comparable, locale differs (C here).
- **`pytest -m "not slow"` on main (9a76afa): 12 failed / 524 passed / 6 deselected / 0 skipped, 262.87 s.**
  This is the L6 local reference (with the caveat above). 524 + 12 + 6 = 542 = Phase 2's full-suite total.
  The 12 failures are exactly the known owner findings, nothing else:
  `test_review_ingest.py::test_mangled_keys_are_401[<lambda>0]`, `[<lambda>2]`, `::test_wrong_scheme_is_401[bearer {k}]`;
  `test_review_schema.py::test_integer_beyond_the_database_column_is_rejected_not_500[turn_index]`,
  `[expected_min_steps]`, `::test_nul_character_is_rejected_not_500[input]`, `[output]`, `[metadata_value]`,
  `[tool_argument]`, `::test_non_finite_number_in_arguments_is_rejected_not_500[NaN]`, `[Infinity]`,
  `::test_non_finite_or_negative_duration_is_a_validation_error[inf]`. 1 warning (StarletteDeprecationWarning).
- Web (existing node_modules, `npm ci` not re-run): `tsc --noEmit` exit 0; Vitest **6 files / 21 tests passed**
  (54.2 s); `vite build` OK (227.30 kB JS, 71.14 kB gzip).
- No STOP: no failure outside the 12 known.

### Task 2 — schema fixes S1–S4 on `draft/owner-fixes` (17bac1b; NOT on main)
- Verified by running before coding: pydantic 2.13.5 `Field(ge=0, allow_inf_nan=False)` rejects inf, -inf, nan and
  the strings "inf"/"Infinity"/"nan" (`finite_number`), keeps -0.0, accepts 1e308; plain `ge=0` rejects nan but
  passes +inf (= S4). **FastAPI 0.142's default 422 handler echoes the input**, so a body holding NaN or a lone
  surrogate (value or key) turned the 422 itself into a **500**; NUL rendered fine. A schema-only fix could not
  meet "422 not 500", so the branch also adds a `RequestValidationError` handler in `api/app.py` (non-owner file;
  same error shape, echoed values made renderable).
- Branch changes: `schema.py` (bounds as named constants; `unstorable_value` walker over every free-form value incl.
  dict keys, iterative; one `model_validator(mode="after")`; `canonical_sha256` raises on non-finite,
  `allow_nan=False`); `api/app.py` handler; new `tests/test_review_schema_fixes.py` (69 cases, incl. golden
  fingerprints computed on main e9308cc: unchanged); `scripts/owner_check.py` schema entry lists the new file.
- `owner_check.py schema` on the branch: **103 passed / 0 failed** (34 earlier schema cases incl. the 9 former
  failures + 69 new). ruff check/format clean. Main is unchanged for owner modules.

### Task 3 — auth policy I1 on `draft/owner-fixes` (d063e12; NOT on main)
- Evidence (primary sources, fetched 2026-10-02): RFC 9110 §11.1 "It uses a case-insensitive token to identify the
  authentication scheme"; RFC 9110 §5.5 "A field value does not include leading or trailing whitespace" and "a
  recipient of CR, LF, or NUL within a field value MUST either reject the message or replace each of those
  characters with SP"; RFC 6750 §2.1 `b64token = 1*( ALPHA / DIGIT / "-" / "." / "_" / "~" / "+" / "/" ) *"="`,
  `credentials = "Bearer" 1*SP b64token`.
- Implemented the owner's policy in `api/deps.py`: scheme case-insensitive (kept); token never stripped, any
  whitespace in it → 401. Test change: only `test_wrong_scheme_is_401[bearer {k}]` (moved to
  `test_lowercase_scheme_is_accepted`, RFC cited); the whitespace cases still assert 401, untouched.
- **Nuance for the owner:** RFC 6750's `1*SP` makes `"Bearer  <key>"` (two spaces) grammatical; the policy rejects
  it (stricter than the RFC). Over a real socket h11 already strips trailing whitespace and httpx refuses a newline
  in a header, so in practice the change affects in-process clients and the double-space form. Not implemented
  differently: an RFC-exact parser would need the `" " + key` case to expect 201, which the prompt forbids.
- `owner_check.py ingest` on the branch: **45 passed / 0 failed** (incl. the 2 slow review tests).
- Branch `pytest -m "not slow"`: **605 passed / 0 failed / 6 deselected** (255.16 s) = main's 536 + 69 new.
- **STOP (owner review)** per the prompt.

### Resume (owner, 2026-10-03): Tasks 1–3 drafts accepted as-is on the branch; continue Tasks 4–9
- Native Postgres had died at 2026-10-02 18:02Z (log: startup process "terminated by exception 0xC0000142", a
  failed crash-restart under memory pressure). Restarted from the scratchpad install (detached `pg_ctl`); available
  118 MB before. The background shell that launched it earlier was reaped by Claude Code for low memory.
- Extra test requested by the owner (branch 23117dc): a 5000-digit integer in `metadata` and in tool `arguments`
  → **HTTP 400** `{"detail":"There was an error parsing the body"}` in both (FastAPI body parse: Python's
  4300-digit int limit fires before the schema), nothing written; test asserts 400 or 422; 2 passed.

### Task 4 — adversarial tests for the passing owner modules (branch 0851998; owner modules NOT edited)
New file `tests/test_review_adversarial.py`, 20 cases: **13 passed / 7 failed**. Not registered in
`owner_check.py` (it spans three modules). First run had 2 more failures that were MY test bug (NFC/NFD project
names are refused, but as `AdminError`, which the test did not expect); fixed the test, not counted as findings.

Findings (input → expected → actual):
- **F1 (scorers/base.py)** `Score(-0.0, "r", False)` → value +0.0 → **-0.0 kept**; persisted via `write_score`,
  `scores.value::text` = **'-0'**.
- **F2 (scorers/base.py)** `Score(10**400, ...)` and `Score(-10**400, ...)` → TypeError/ValueError like every other
  bad value → **OverflowError: int too large to convert to float** (from `math.isfinite`).
- **F3 (scorers/base.py + queue retry)** details `{"x": object()}`, `{"at": datetime}`, `{"x": nan}` through the real
  worker (`run_once`, max_attempts 3, backoff 0) → refused at `Score` construction or dead after ONE scorer call →
  **scorer called 3 times, job dead after attempt 3, 0 scores written**; last_error `TypeError: Object of type
  object/datetime is not JSON serializable`, and for NaN Postgres `invalid input syntax for type json … Token "NaN"
  is invalid` (Python's encoder writes NaN; jsonb refuses it).
Passing (no finding): NFC and NFD "café" project names refused (DB CHECK → AdminError) and as trace ids (422
pattern), so normalisation never reaches turn_id; max_attempts=1 through the worker: dead after one call;
max_attempts 0 / -1 refused at enqueue (CHECK); saturation within ADR-010's bound — measured overshoot **0** at
cap 4 with 16 concurrent 2-turn traces (2 × 201, 14 × 429; one run, so the race simply did not open, not proof it
cannot), and a single 200-turn trace at cap 1 → 201 with 200 jobs (**overshoot 199 from one request**, inside the
ADR's "requests × turns × scorers"); metadata-only project with LLM scorers enabled gets programmatic jobs only
(default `("task_completion",)` → 0 jobs; all four → {tool_call_correctness, path_efficiency}); NEEDS_CONTENT equals
the scorer classes; ints coerced to float.

### Task 5 — proposals (all PROPOSED; nothing accepted)
- 5a `docs/review/proposed/adr-013c-content-storage-default.md`: evaluates "default ON with a redaction hook, OFF as a
  named degraded mode". Facts checked 2026-10-03: no redaction code exists; **no delete/retention path exists**
  in `src/ledger` (audit_log append-only); content off ⇒ no LLM scorer jobs. Recommendation (mine): keep OFF now,
  name the degraded mode in the README (4 undetected kinds: prompt_change, tool_schema_break, retrieval_degrade,
  hallucination), build a client-side redaction hook + retention/delete first, then revisit. README wording for
  both outcomes included.
- 5b `docs/review/proposed/nexus-tool-calls-gap-decision.md`: options A–D with cost to L2 and to the CI gate;
  re-checked that 0 tool calls ⇒ both programmatic scorers 1.0 (`programmatic.py:32,102`) ⇒ no Nexus programmatic
  case can ever fire. Recommendation (mine): **A** (leave + disclose); no option gives a Nexus gate (no Nexus agent
  endpoint); B is a trap.
- 5c ADR-006a: status line unchanged (PROPOSED); new section "What L3 must show before this ADR can be accepted":
  n ≥ 50 real unseen turns, owner's blind labels committed before scoring, ≥ 10 minority-label turns (owner sets),
  frozen decomposed scorer, Spearman ρ with Fisher-z and bootstrap 95% CIs, Cohen's κ at the case threshold with
  bootstrap CI + 2×2 table, decision rule (ρ ≥ 0.7 and κ ≥ 0.6 owner-set; ρ < 0.4 withdraw). Computed: at n = 50 a
  ρ of 0.70 has CI ≈ 0.52–0.82; the lower bound reaches 0.70 only at ρ ≈ 0.82.

### Task 6 — L2 preparation (SYNTHETIC dry run; the real Nexus run NOT done)
Executed natively (API = uvicorn on native PG 16.2; no Docker). Generator byte-identical to the committed workload
(208 questions); workload runner 208 new → re-run 208 replayed (0 conflicts/failures/agent errors); Nexus adapter on a
synthetic Nexus-shaped DB: 216 imported (older run excluded by `--since`, 4 failed-only skipped) → re-run 216
replayed; 0 Nexus turns with tool calls (known gap); `/v1/stats` 200. Probe artefact: my GET health probe of the
seeded agent reported "not up" (it serves POST only); the runner reached it fine. Results + owner checklist appended
to `docs/runbooks/L2-nexus-run.md`. Throwaway DBs `l2dry_*_20261002204150` left on the scratch PG cluster.

### Task 7 — push-readiness (real repo history untouched; nothing pushed)
- (a) On main: `.gitignore` has `.env.*` (with `.env.example` NOT ignored, checked by `git check-ignore`), `.coverage`,
  `htmlcov/`, `web/coverage/`, `*.gguf/*.safetensors/*.bin`, `scratchpad/`; pyproject description says "candidate
  cases with recorded signatures" (no dedup claim). PASS.
- (b) Rewrite prepared on a throwaway clone in the scratchpad with `git-filter-repo` 2.47.0 (scratch venv) + mailmap
  → placeholder `ID+hashithhh@users.noreply.github.com`: per-commit trees identical (main 126, draft 125), tip trees
  equal the real repo's (f78bf7e5…, 9bc6f254…), 130/130 commits show the placeholder as author and committer, 0
  objects contain the old address. **Owner must supply the real noreply address.** Applying it changes every
  commit hash and needs a force push: `origin/main` (9a76afa, 120 commits) already carries the personal address.
- (c) Step 0.3 commands (A reachable files, B identities/messages, C all objects with READ-FAIL reporting) tested
  with a hit and a no-hit pattern; written into the runbook. One transient `fatal: unable to stream` on a 164 KB blob
  during the first test; re-read OK, `git fsck` clean.
- (d) `docs/runbooks/first-push-and-ci.md` updated: first push recorded; **CI run 37000555947 observed via `gh`**:
  lint-and-test failed only at pytest with **12 failed / 524 passed / 6 deselected (52.92 s) = the local reference**;
  web success; compose smoke skipped (needs lint-and-test). checkout@v4, setup-python@v5, setup-node@v4 were
  "forced to run on Node.js 24" and succeeded; @v7 bump still recommended, not applied.

### Task 8 — honesty pass (PROPOSED patch, NOT applied)
`docs/review/proposed/honesty-pass-run5.patch` (README 26 lines, pyproject 1, results-ledger +1 appended row;
`git apply --check` clean on main) + `honesty-pass-run5.md` (11 flags with evidence). Main flags: "trustworthy"
(L3 unmeasured); the gate sentence omits L5c's 1/5 on the default storage; dedup row says "Candidate" though no
dedup ships; judge row says "used as a gate" though **no code uses σ/reliability as a gate** (searched); stale "no
remote / CI never ran" text; CI on main is red (12 findings) and no deletion/retention path — both missing from
"What is not shown"; pyproject "merge-gating CI"; the L1b ledger row's "ships as the default" not acted on
(append-only clarification row proposed). Prior art already named first; L4/L4c/L5c failures already stated.

### Task 9 — final suites (2026-10-02 ~21:06–21:23Z)
| | main (e124454) | draft/owner-fixes (0851998) |
|---|---|---|
| full `pytest` (incl. slow) | **530 passed / 12 failed / 0 skipped** (420.40 s) | **626 passed / 7 failed / 0 skipped** (496.98 s) |
| failures | the 12 known owner findings (schema 9, ingest-auth 3) | the 7 Task 4 findings (F1 ×2, F2 ×2, F3 ×3); all 12 main failures pass |
| `pytest -m "not slow"` | 524 / 12 / 6 deselected (Task 1) | 605 / 0 / 6 deselected (Task 3, before the 22 later tests) |
| ruff check + format | clean (110 files) | clean (112 files) |
Branch total 633 = main 542 + 69 (schema fixes) + 2 (5000-digit) + 20 (adversarial). Test DB: native PG 16.2 (caveat in
Task 1). Results-ledger rows appended (3, append-only): test-suite reference (not L6), L2 synthetic dry run, saturation
overshoot (exploratory).

## FINAL REPORT — run 5 (2026-10-02 17:33Z → 2026-10-03)
- Owner modules on main: unchanged. Owner fixes + review tests: branch `draft/owner-fixes` (17bac1b, d063e12, 23117dc,
  0851998), never merged, never pushed. Nothing pushed; no history rewritten in the real repo; no ADR accepted;
  Nexus untouched; Docker never started this run.
- Owner-only next steps: read/adopt `draft/owner-fixes` (and decide F1–F3); L3 blind labels (criteria now in
  ADR-006a's last section); L2 real run (checklist in the L2 runbook); noreply address + whether to rewrite and
  force-push (runbook §5); step 0.3 scan with your regex (runbook §6); decide ADR-013c, the Nexus gap (A recommended),
  the honesty patch, the @v7 action bump.

## RUN 6 (owner prompt "Ledger, run 6: high-workload session"), 2026-10-03 20:0xZ– (2026-10-04 01:3x IST–)
Rules: owner modules edited only on `draft/owner-fixes` (never merged); no push / force-push / history rewrite;
no ADR accepted; nothing created or edited on GitHub (read-only `gh` only); no L2/L3 run, no labels, no scores
viewed; no time estimates.

### Task 1 — baseline
- RAM at start: available **375 MB** of 15,677 MB (re-samples 612, 468, 462). Top private: `vmmem` 55708
  **4,104 MB** (the same Hyper-V VM as runs 4-5; both WSL distros Stopped), WhatsApp 924, chrome 919, dwm 908,
  claude 687/546, ChatGPT Classic 623, mysqld 587. `.wslconfig` still `memory=2GB, swap=4GB`.
  **Docker not started** (needs ≈ 2.7 GB available). Test DB = **native PostgreSQL 16.2** from the run-5 scratchpad
  install (127.0.0.1:55433; it was down: clean shutdown 2026-10-02 21:25Z; restarted with detached `pg_ctl`).
- `git status`: clean except the owner's untracked `Claude outputs/`. Branches: `main` (5b2ad26, **10 ahead of
  `origin/main`**), `draft/owner-fixes` (0851998, never pushed); remote `origin` =
  `https://github.com/hashithhh/ledger.git`.
- `gh` (authenticated as hashithhh, read-only queries): `gh repo view` → **`"visibility":"PRIVATE","isPrivate":true`**,
  `pushedAt` 2026-10-02T11:21:14Z, default branch `main`. `gh run list --limit 5` → one run only: 37000555947
  (ci, main, push, completed **failure**, 1m24s, 2026-10-02T11:21:29Z).
- **`pytest -m "not slow"` on main 5b2ad26 (native PG): 12 failed / 524 passed / 6 deselected, 201.10 s**, 1 warning.
  The 12 = the known owner findings (ingest-auth 3, schema 9), identical list to run 5. No new failure → no STOP.
- Web (existing node_modules): `tsc --noEmit` exit 0; Vitest **6 files / 21 tests passed** (44.06 s); `vite build`
  OK (227.30 kB JS, 71.14 kB gzip).

### Task 2 — scorers/base.py F1–F3 on `draft/owner-fixes` (2a61a17; NOT on main) — POLICY, owner may overrule
- Connection dropped mid-task; state then (shown to the owner): on the branch, base.py and the new test file copied in
  full but uncommitted, no stash. Resumed with the owner's corrections.
- `NotScorable` is defined in `scorers/base.py`, so no queue.py/worker.py change was needed (no STOP).
  `worker.py:52` retries every exception except NotScorable; therefore **`InvalidScore(NotScorable, ValueError)`**
  is raised for every ValueError path in `Score` (value out of range incl. huge ints, non-finite, blank rationale,
  bad details): a deterministic Score failure dead-letters after ONE scorer call. TypeErrors stay TypeError (the
  frozen `test_low_confidence_must_be_bool` requires TypeError) and are still retried — judgement call.
- F1: -0.0 → +0.0. F2: ints compared before float conversion → InvalidScore (never OverflowError); bool = TypeError.
- F3 bounds (policy): JSON with allow_nan=False; **str keys only** (json.dumps would coerce 1/True keys); no U+0000,
  no lone surrogate (strings and keys); **depth ≤ 32**; **≤ 1 MiB (1,048,576 B) of compact UTF-8 JSON**. Justification:
  measured largest details over the review TURNS = 126 B (programmatic), a judge-shaped details = 382 B; details are
  copied into case snapshots and served by `/v1/turns`; 1 MiB ≈ 1/5 of the 5,000,000-byte ingest body limit; depth
  keeps json.dumps / jsonb parsing far from recursion limits; a node-count guard stops cycles/DAG blow-ups.
- Tests: new `tests/test_review_scorer_base_fixes.py` (**65 cases**: boundaries at and one past each bound, bad
  types, worker path, transient errors still retry 3× to dead, jsonb round trip at both bounds, and an **end-to-end
  production-path test**: real `build_handler` + `run_once` + queue.py on Postgres, a registered scorer returning bad
  details → **scorer called once, job dead at attempt 1, 0 scores, last_error "NotScorable: …"**). **One existing
  test changed, per owner instruction:** `tests/test_review_scorer_base.py::test_score_does_not_validate_details_serialisability`
  body `assert Score(0.5, "r", False, {"x": object()}).details` → `with pytest.raises(ValueError): Score(...)`, comment
  rewritten to say the owner endorsed F3; name kept. No other existing test touched. `owner_check.py` scorer_base entry
  lists the new file.
- RAM before runs: 1,648 / 1,763 MB available. Native PG 16.2 (55433).
- **`owner_check.py scorer_base`: 130 passed / 0 failed.** **Branch full suite (incl. slow): 698 passed / 0 failed /
  0 skipped, 378.08 s** (= run-5 branch 633 + 65 new; the 7 run-5 Task 4 findings now pass). ruff check/format clean.

### Task 3 — adoption aid (docs only; no code changed)
`docs/review/adoption/`: README + per module `<module>.md` (guarantees, contract-sheet cold questions C1–C5, five
harder questions H1–H5) and `<module>.ANSWERS.md` (answers citing file:line on the branch at 2a61a17) for identity,
schema, ingest, queue, scorer_base; `findings-while-writing.md` (7 findings, none fixed): turn-list order changes the
fingerprint (→ 409); Score accepts NUL / lone surrogate in rationale; details mutable after validation; Score
TypeErrors still retried; a >4300-digit int in a judge reply escapes `parse_judgement` (llm.py:34); tool_call_correctness
echoes argument values into details/rationale unbounded; labelling docstring says parent dir, code searches grandparent.

### Task 4 — honesty patch on branch `docs/honesty-pass` (6ff3d06; NOT merged)
- Branch from main 2235f29; `git apply --check` clean; applied unchanged. Diff stat: README.md 26 (+16/−10),
  docs/results-ledger.md +1 (appended row), pyproject.toml 2 (+1/−1): 3 files, 18 insertions, 11 deletions.
- Checks: ruff check/format clean; pyproject parses; README + results-ledger relative links resolve; README tables
  column-consistent. Pre-existing on main (not the patch): results-ledger line 44 renders 2 extra cells (unescaped
  `|Δσ|`; append-only ledger, so finding only). Re-verified 2026-10-04: no code uses σ/reliability as a gate; no
  delete/retention path in `src/ledger`.
- RAM 1,512 MB; native PG. **`pytest -m "not slow"`: 12 failed / 524 passed / 6 deselected (221.83 s)** = main.
- Claims I now think the patch gets wrong or leaves loose: (1) README intro still says the gate exists "to block a
  merge", while the pyproject line was softened to "a CI gate command"; blocking needs the user's branch protection and
  was never exercised — tighten to "exits non-zero so a required check can block a merge". (2) Its L6 wording ("the
  gate has never run in CI") is right per the pre-registration, but conflicts with the run-6 prompt calling this
  repo's CI timing "the first L6 measurement" (see Task 5) — owner to settle the definition. Otherwise all 11 still hold.

### Task 5 — CI timing from run 37000555947 (read-only `gh run view --json`; step times have 1-s resolution)
| Job | Conclusion | Wall-clock | Notes |
|---|---|---|---|
| `lint-and-test` | failure | **78 s** (11:21:34–11:22:52Z) | containers 10 s, pip install uv 3 s, `uv sync` 2 s, ruff 0 s, action/workflow lint 2 s, **pytest -m "not slow" 55 s** (failed: 12/524/6, the known findings) |
| `web` | success | **25 s** (11:21:33–11:21:58Z) | `npm ci` 4 s, lint 1 s, Vitest 12 s, build 1 s |
| `image-and-compose-smoke` | skipped | 0 s | `needs: lint-and-test` |
| **Run total** | failure | **84 s** (created 11:21:29Z → updated 11:22:53Z; `gh run list` shows 1m24s); job time summed 103 s (jobs ran in parallel) | attempt 1, head 9a76afa |
Caveats: one run; GitHub-hosted `ubuntu-latest`; counts 524/12/6 matched local; the compose-smoke job never ran, so a
green run will be longer (UNVERIFIED by how much). **Definition conflict, flagged:** the prompt asks for this as "the
first L6 measurement", but L6 is pre-registered as the **gate's** wall-clock (`ledger run` over a promoted suite in an
agent repo's CI; results ledger + runbook §3; target < 5 min, kill > 15 min). Recorded here as requested, labelled as
this repo's own CI; **not added to the results ledger as L6** pending the owner's call.

### Task 6 — L3 readiness (nothing labelled; no score viewed or computed)
- `python -m ledger.labelling` verified end to end on a SYNTHETIC fixture (scratchpad): 3 labels written with
  id/task_completed/grounded/order/seed/labelled_at_utc; top-level source/_meta/expected/kind hidden; refuses (exit 2)
  on scorer output in `results/calls.jsonl` and on a top-level `rationale`. No repo tool computes or shows L3 scores.
- Leaks/findings (not fixed): L-1 nested `score`/`verdict`/`label` inside tool_calls / context items are printed; L-2 id
  printed verbatim; L-3 scorer output under an unrecognised filename (e.g. `judgements.jsonl`) not detected without
  `--check`; L-4 scores in Ledger's Postgres invisible to the check; L-5 empty turns file → exit 0; L-6 docstring
  "parent" vs code "grandparent".
- Pool (counts only): P0 `probe/data` 15 (owner-usage 8, synthetic 7) — all scored in P0; L1b `probe/v3/data` 30
  synthetic — scored; `probe/candidates/` has no export; no Ledger DB running; Nexus not running (no DSN). **0 unseen
  real turns exist locally → 50 blind labels cannot be drawn today**; they need a fresh Nexus export minus the 15 P0
  ids. Exact commands + label location (`probe/candidates/l3_labels.jsonl`, gitignored → commit its SHA-256):
  `docs/runbooks/L2-L3-preflight-run6.md` §3–5.

### Task 7 — L2 preflight (L2 NOT run)
Nexus not running (3000/8000/5432 not listening; Nexus at b5ee7f2, untouched); `PGPASSWORD`, `LEDGER_API_KEY`,
`NEXUS_EXPORT_DSN` unset (presence checked only), no pgpass; no Ledger instance running (8080 not listening; Docker
off); compose default scorers = the two programmatic ones. Gap option A: count unaffected; both tool scorers report
placeholder 1.0/low-confidence on every Nexus turn → "not measured on Nexus". Ordered checklist + what to record:
`docs/runbooks/L2-L3-preflight-run6.md` §2. New ordering constraint: draw L3 turns from before L2's `--since`.

### Task 8 — email and push readiness (nothing pushed; real history untouched)
Repo **PRIVATE**, 0 forks, 0 PRs, remote branches: main only, no tags (read-only `gh`). Throwaway-clone rewrite
refreshed in the run-6 scratchpad (main 133 / draft 126 / honesty 133 commits; 139 distinct): per-commit trees identical
on all three branches, tip trees equal the real repo's, 278 author/committer fields → placeholder only, **0/664 objects
contain the old address**. Primary source (GitHub docs "Removing sensitive data…", fetched 2026-10-04): old commits stay
reachable by SHA in cached views / PRs / forks until GitHub Support GCs; **no period stated → retention UNVERIFIED**.
Command sequences for private (7a, force-push or delete+recreate) and public (7b) and the step-0.3 scan (7c: A and B
run with a placeholder → no output; positive controls A 8 files, B 6 lines) in `docs/runbooks/first-push-and-ci.md` §7.

### Task 9 — decision sheet (PROPOSED; nothing accepted)
`docs/review/proposed/owner-decisions-run6.md`: 8 rows (content default keep OFF; Nexus gap A; apply honesty patch with
two tweaks; ADR-006a stays PROPOSED but fix owner-set L3 values now; @v7 bump; Groq left incomplete; L6 keeps the
pre-registered gate definition; adopt draft/owner-fixes per item), each with options, recommendation, code/doc impact,
README wording.

### Task 10 — final runs (native PostgreSQL 16.2 on 55433; Docker never started this run)
| | main (effa533) | draft/owner-fixes (2a61a17) | docs/honesty-pass (6ff3d06) |
|---|---|---|---|
| full `pytest` (incl. slow) | **530 passed / 12 failed / 0 skipped** (324.96 s; RAM 448 MB before) | **698 passed / 0 failed / 0 skipped** (362.21 s; RAM 859 MB before) | not run (docs-only branch) |
| `pytest -m "not slow"` | 524 / 12 / 6 deselected (5b2ad26, Task 1) | — | 524 / 12 / 6 deselected (Task 4) |
| failures | the known 12 (diffed against Task 1's list: identical) | none | the known 12 |
| ruff check + format | clean (112 files) | clean (115 files) | clean (112 files) |
Branch total 698 = run-5 branch 633 + 65 new F1–F3 tests. Results ledger: two rows appended (run-6 test reference;
this repo's CI job timing, both labelled "not L6"). Note: `docs/honesty-pass` also appends a ledger row at the same
place, so applying it now needs a keep-both resolution. Cleanup: dropped the two synthetic `l2dry_*_20261002204150`
databases (ledger_test and postgres kept); native Postgres stopped; Docker not started; `wsl --shutdown` run (RAM after:
see the final report in the owner's transcript).

## FINAL REPORT — run 6 (2026-10-03 20:0xZ → 2026-10-04)
- Nothing pushed; no history rewritten in the real repo (rewrite only on a throwaway clone); no ADR accepted; nothing
  created or edited on GitHub; Nexus untouched; L2/L3 not run; nothing labelled; no score viewed.
- Owner modules on main unchanged. Branch `draft/owner-fixes`: +2a61a17 (F1–F3). Branch `docs/honesty-pass`: 6ff3d06.
- Owner-only next steps: `docs/review/proposed/owner-decisions-run6.md` (8 decisions), adoption aid
  `docs/review/adoption/`, L2/L3 commands `docs/runbooks/L2-L3-preflight-run6.md`, rewrite/push
  `docs/runbooks/first-push-and-ci.md` §7.

## RUN 7 (owner prompt "Ledger, run 7 (final of the night)"), 2026-10-03 ~21:15Z– (2026-10-04 IST)
Rules as run 6; non-owner fixes (labelling, llm.py, programmatic.py, worker.py, docs) allowed on main with tests.

### Task 1 — baseline
RAM available 703 MB (`vmmem` 4,104 MB still present); Docker not started; native PostgreSQL 16.2 restarted from the
run-5 scratchpad install (55433). `git status`: clean except `Claude outputs/`; branches main 51fa0d8 (16 ahead of
origin), draft/owner-fixes 2a61a17, docs/honesty-pass 6ff3d06; no stash. **`pytest -m "not slow"` on main 51fa0d8:
12 failed / 524 passed / 6 deselected (199.60 s)**; failure list identical to run 6. No STOP.
Read-first check: no contradiction. Note: `parse_judgement` in llm.py is a declared verbatim copy of the probe's
(parity-tested on fixed inputs), so the Task 3 parse fix wraps it instead of editing it.

### Task 2 — labelling tool integrity (main; non-owner)
`src/ledger/labelling.py` rewritten (same CLI + labels format; new flags `--search-root`, `--ledger-dsn-env`,
`--skip-ledger-check`, `--allow-scorer-fields`); new `tests/test_labelling_blind.py` (20 cases, synthetic) + the 4
existing `tests/test_labelling.py` cases unchanged: **24 passed** (native PG). Policy choices:
- (a) STRIP_KEYS (score(s), verdict(s), label(s), expected*, regression(_kind), judgement/judgment(s), rationale,
  low_confidence, fault(_kind), injected/injection, task_completed, grounded; any depth, case/`_`/`-` ignored) are
  stripped from shown fields; summary prints counts only ("stripped from N", "flagged N", "rejected N"). Top-level
  scorer/label/case fields → whole file refused unless `--allow-scorer-fields` (then stripped).
- (b) ids never shown; key `k` + 10 hex of sha256(seed, id), stable per seed; map in `<labels>.keys.jsonl`. **Hidden:**
  id, source, `_meta` (run_id, message_id, attribution_status, created_at, model_used, n_retrievals,
  tool_calls_recorded), every non-shown top-level field, nested STRIP_KEYS. **Flagged (count):** shown text naming
  path_loop / prompt_change / tool_schema_break / retrieval_degrade / hallucination / FAKE_SCORE / inject, or embedding
  a `"score":`-like JSON field. Tool-call names and arguments stay visible (content). The labels file still records
  real ids (format kept so existing tests pass) — do not open it while labelling.
- (c) scorer output detected by content in any file under the search root (JSON doc / JSON lines / text line with a
  score word + an id); bounded scan (MAX_FILES 20,000, files ≤ 50 MB, skips .git/node_modules/.venv/caches/binary).
- (d) read-only query (`default_transaction_read_only=on`) for scores on trace ids = id, `nexus-<_meta.message_id>`, or
  a 64-hex turn id; unset DSN or unreachable DB → refused unless `--skip-ledger-check`.
- (e) empty / fully-rejected (no question and no answer left) → exit 2. (f) docstring now says GRANDPARENT (kept: it
  reaches probe/results for probe/candidates files); drive root and home refused.
Leak re-audit via the CLI on a synthetic fixture: L-1..L-6 all CLOSED (test ids in the final report).
`docs/results-ledger.md` line 44: `|Δσ|` escaped to `\|Δσ\|` (rendering only; row now 6 cells = header; no row in
the file mismatches its table header). `docs/runbooks/L2-L3-preflight-run6.md` §6: new L3 command.

### Task 3 — judge retry semantics (main 417b710; branch 11fc03d cherry-pick + b-commit below)
Scripted fake judge served over real HTTP; production path (`build_handler` + `run_once` + queue.py) on native PG;
max_attempts 3, backoff 0; one fresh DB per scenario. **Before (draft/owner-fixes 2a61a17):**
    (i) out-of-range once, then valid                -> {"judge_calls": 2, "state": "done", "attempts": 1, "scores": 1, "parse_attempts": "2", "last_error": ""}
    (ii) usage NaN once, then valid                  -> {"judge_calls": 1, "state": "dead", "attempts": 1, "scores": 0, "parse_attempts": null, "last_error": "NotScorable: details['usage']['total_tokens']: non-finite number (nan) is not valid JSON"}
    (ii) model NUL once, then valid                  -> {"judge_calls": 1, "state": "dead", "attempts": 1, "scores": 0, "parse_attempts": null, "last_error": "NotScorable: details['model_reported']: contains U+0000 (NUL), which cannot be stored"}
    (iii) 5000-digit in judgement once, then valid   -> {"judge_calls": 2, "state": "done", "attempts": 2, "scores": 1, "parse_attempts": "1", "last_error": ""}
    (iii) 5000-digit in judgement always             -> {"judge_calls": 3, "state": "dead", "attempts": 3, "scores": 0, "parse_attempts": null, "last_error": "ValueError: Exceeds the limit (4300 digits) for integer string conversion: value has 5001 digits; use sys.set_int_max_st"}
    (iii) 5000-digit in envelope once, then valid    -> {"judge_calls": 2, "state": "done", "attempts": 2, "scores": 1, "parse_attempts": "1", "last_error": ""}
    NUL rationale once, then valid                   -> {"judge_calls": 2, "state": "done", "attempts": 2, "scores": 1, "parse_attempts": "1", "last_error": ""}
    usage NaN always                                 -> {"judge_calls": 1, "state": "dead", "attempts": 1, "scores": 0, "parse_attempts": null, "last_error": "NotScorable: details['usage']['total_tokens']: non-finite number (nan) is not valid JSON"}
Finding confirmed: unstorable judge-reply metadata reached Score as InvalidScore → NotScorable → **dead at attempt 1**;
a >4300-digit integer escaped `parse_judgement` as a raw ValueError (job-level retry, not a parse failure).
**Fixes:** main 417b710 — `parse_reply` wraps the verbatim `parse_judgement` and records the over-long-int ValueError
as a parse failure (parity tests untouched; 3 new tests). Branch — llm.py checks the rationale (→ parse failure, same-
prompt retry) and the details (→ `JudgeError`, job retried to its cap) BEFORE `Score`; programmatic InvalidScore still
dies at attempt 1. New `tests/test_judge_retry_semantics.py` (13 cases). queue.py unchanged → no STOP. **After:**
    (i) out-of-range once, then valid                -> {"judge_calls": 2, "state": "done", "attempts": 1, "scores": 1, "parse_attempts": "2", "last_error": ""}
    (ii) usage NaN once, then valid                  -> {"judge_calls": 2, "state": "done", "attempts": 2, "scores": 1, "parse_attempts": "1", "last_error": ""}
    (ii) model NUL once, then valid                  -> {"judge_calls": 2, "state": "done", "attempts": 2, "scores": 1, "parse_attempts": "1", "last_error": ""}
    (iii) 5000-digit in judgement once, then valid   -> {"judge_calls": 2, "state": "done", "attempts": 1, "scores": 1, "parse_attempts": "2", "last_error": ""}
    (iii) 5000-digit in judgement always             -> {"judge_calls": 6, "state": "dead", "attempts": 3, "scores": 0, "parse_attempts": null, "last_error": "JudgeError: judge output failed strict parse twice: invalid JSON: Exceeds the limit (4300 digits) for integer string con"}
    (iii) 5000-digit in envelope once, then valid    -> {"judge_calls": 2, "state": "done", "attempts": 2, "scores": 1, "parse_attempts": "1", "last_error": ""}
    NUL rationale once, then valid                   -> {"judge_calls": 2, "state": "done", "attempts": 1, "scores": 1, "parse_attempts": "2", "last_error": ""}
    usage NaN always                                 -> {"judge_calls": 3, "state": "dead", "attempts": 3, "scores": 0, "parse_attempts": null, "last_error": "JudgeError: judge reply cannot be stored: details['usage']['total_tokens']: non-finite number (nan) is not valid JSON"}

### Task 4 — draft-branch hardening (branch 7ef29a9; argument cap also on main db86ef3)
- 4a (branch) `Score`: rationale with U+0000 / lone surrogate → `InvalidScore` (programmatic: dead at attempt 1,
  tested on the production path); judge origin pre-checked in llm.py (Task 3) → parse failure, stays retryable.
- 4b (branch) `details` deep-copied after validation; test mutates the caller's dict (nested list/dict, new NaN key)
  and the Score is unchanged. **Judgement call:** one assertion in my own run-6 draft test
  `test_review_scorer_base_fixes.py::test_details_exactly_at_the_size_bound_are_accepted` changed `details is ok` →
  `details == ok` (identity cannot hold once details are copied). No owner or original review test touched.
- 4c (main db86ef3 → branch 0b83907) `tool_call_correctness`: jsonschema message quoted into details/rationale cut to
  **200 chars** + marker `…[truncated N chars]`; **≤ 100 problems** kept in details + `problems_omitted`. Worst case
  ≈ 46 KB/score (100 × (200-char name + 200-char message + ~60)), far under the 1 MiB F3 bound; 200 chars keep the
  schema keyword and value start a reviewer reads. Value and scorer version (`prog-tool_call_correctness/v1`) unchanged
  — judgement call (diagnostic text only). 3 tests (2 MB argument; 125 bad calls; unchanged small case).
- 4d RAM 713 MB before owner_check / 661 MB before the suite; native PG. **`owner_check.py scorer_base`: 149 passed /
  0 failed** (owner_check now also lists the hardening and judge-retry files). **Branch full suite (incl. slow):
  723 passed / 0 failed / 0 skipped (342.19 s)** = 698 + 13 judge-retry + 3 parse_reply + 3 arg-cap + 6 hardening.

### Task 5 — turn order (report only; no code changed)
`docs/review/turn-order-analysis-run7.md`. Reproduced end to end (TestClient, throwaway DB): `[0,1]` → 201; same → 201
replay; `[1,0]` → **409 trace_conflict**; an out-of-order first send replays when resent identically. Neither the
contract sheet (key order only), ADR-009 ("any key order") nor any test pins list order; one run-5 golden fingerprint
payload is out of index order. Recommendation **B** (sort by turn_index inside canonical_sha256; re-pin one golden
digest; only replays of old out-of-order traces are affected and cannot be re-fingerprinted — raw payloads are not
stored). One-line statements for A and B in the doc.

### Task 6 — adoption aid refresh (docs only)
All `docs/review/adoption/*` headers now cite **draft/owner-fixes 7ef29a9**. Between 2a61a17 and 7ef29a9 only
`scorers/base.py`, `scorers/llm.py`, `scorers/programmatic.py` changed (`git diff --stat`), so identity/schema/ingest/
queue citations still hold; `scorer_base.md` / `.ANSWERS.md` rewritten with new line numbers (checked against the
branch) and H4–H10 (why InvalidScore is both NotScorable and ValueError; judge metadata → JudgeError → attempt 2;
judge rationale → parse failure; deep copy; argument cap; which tests prove it). `findings-while-writing.md` gained a
status table (5 CLOSED, 2 OPEN). New `ADOPTION-ORDER.md` (schema → ingest/auth → identity → queue → scorer_base;
commands; "adopted" = retyped + answers without the ANSWERS file + owner_check + not-slow suite). Stale
`programmatic.py:32,102` citations on main fixed to `:47,124` (nexus gap decision, L2/L3 preflight).

### Task 7 — green-CI preview without pushing (branch `ci-preview` 780a0f7, LOCAL ONLY, never pushed)
`ci-preview` = main f07de5a + draft/owner-fixes 7ef29a9 (merge; llm.py conflict → draft version = main's parse_reply +
judge pre-checks). CI steps in order, locally: `uv lock --check --offline` consistent (uv sync not run: shared .venv);
`ruff check .` + format pass (118 files); check-jsonschema ×2 pass; actionlint pass; **`pytest -m "not slow"` 736 passed
/ 0 failed / 7 deselected (250.74 s, native PG; RAM 331 MB before)**; web `npm ci` exit 0, lint pass, Vitest 6/21
passed, build OK; compose smoke NOT run (Docker could not start). Push commands for after the email rewrite + L6
caveat: `docs/runbooks/first-push-and-ci.md` §8. Finding: `.github/workflows/ci.yml` header comment is stale.

### Task 8 — final runs (native PostgreSQL 16.2 on 55433; Docker never started this run)
| | main (5f3474c) | draft/owner-fixes (7ef29a9) | ci-preview (780a0f7, local only) |
|---|---|---|---|
| full `pytest` (incl. slow) | **556 passed / 12 failed / 0 skipped** (294.22 s; RAM 776 MB before) | **723 passed / 0 failed / 0 skipped** (353.10 s; RAM 590 MB) | **743 passed / 0 failed / 0 skipped** (361.35 s; RAM 417 MB) |
| failures | the known 12 (diffed against run 6's list: identical) | none | none |
| `ruff check .` + `format --check src tests migrations` | pass (113 files) | pass (117 files) | pass (118 files) |
Counts: main 556 = 530 + 20 labelling + 3 parse_reply + 3 arg-cap; draft 723 = run-6 698 + 13 judge-retry + 3 + 3 +
6 hardening; ci-preview 743 = 723 + 20 labelling. One results-ledger row appended (run-7 test reference, not L6).

## FINAL REPORT — run 7 (2026-10-04)
Nothing pushed; no real history rewritten; no ADR accepted; Nexus untouched; nothing labelled; no score on real turns
viewed or computed; owner modules edited only on draft/owner-fixes (base.py) with DRAFT commits; identity.py,
queue.py, schema.py, api/ingest.py untouched. New on main: labelling hardening, parse_reply, argument cap, turn-order
analysis, ADOPTION-ORDER.md, runbook §8. New on the branch: judge pre-checks, rationale check, deep copy (+ the two main
fixes cherry-picked). Local-only branch ci-preview. Owner next steps: ADOPTION-ORDER.md, owner-decisions-run6.md +
turn-order decision, L3 (runbook L2-L3 §4/§6), L2 (§2), email rewrite (§7a), scan (§7c), push, first green CI (§8).

## Completion session — 2026-10-08

Owner requested completion and granted full access after being told that the owner-module fixes
were prepared separately. Integrated ci-preview (prepared fixes, not a claim of personal rewriting).
Main before changes: 12 failed / 550 passed / 6 deselected, 163.43 s; isolated ci-preview full suite:
743 passed, 291.24 s. Updated full suite: **768 passed / 0 failed**, 285.24 s, including slow tests.

New work: scorer-version pinning in eval-run snapshots (migration 0010, ADR-020; reproduced false
pass before fixing); frozen L1b decomposed scorer as explicit opt-in with 72-combination parity
(ADR-021; ADR-006a default remains proposed); synthetic real-Action CI exercise; verified v7
checkout/setup-python/setup-node updates; README honesty corrections and current architecture/progress.

Web 21/21 + build; Ruff/format; workflow schema/actionlint; uv lock offline; Compose config; wheel
build/assets; frozen L1b hash verification all pass. Native PostgreSQL 16.2, isolated scratch cluster,
loopback 55433, locale C, durability defaults, 16 MB buffers. No real judge call or owner label.
Hosted CI completed after this checkpoint; see the final run below and docs/progress.md.

### Hosted CI and Nexus bridge — 2026-10-08 UTC / 2026-10-09 IST

Private verification branch completion-20261008. First run 37824179516 found a pytest entrypoint
import issue in the new fixture test (local python -m pytest versus CI pytest); fixed in ab888ba
and verified with the console pytest entrypoint. Run **37824388429 PASS**: 761 passed / 7 deselected
(75.41 s), web 21 tests/build pass, container build/Compose SMOKE PASS, actual Action unchanged
synthetic agent 3/3 cases passed and injected path_loop 3/3 regressed. This is not L6.

Read-only Nexus investigation found the existing /agents/query endpoint. Added a Ledger-side callable
bridge with 18 contract tests; no Nexus application edits. Its response has no context/tools, explicitly
disclosed, so it supports task-completion-only suites. Added docs/examples/nexus-ledger-gate.yml and
copied it to Nexus/.github/workflows/ledger-gate.yml (manual; secrets/live services required).
An existing Nexus .git/index.lock prevented staging/committing the new workflow; lock left untouched,
all pre-existing application edits left untouched. Real L2/L3/L6 remain unmeasured.

Final verification on main, 2026-10-09 IST: local full suite **786 passed / 0 failed** including slow tests (288.15 s). Hosted CI run [37825307927](https://github.com/hashithhh/ledger/actions/runs/37825307927) PASS: Python 779 passed / 7 deselected, web 21 passed/build, container and Compose smoke passed, and the actual Action passed the unchanged synthetic fixture and rejected the injected path_loop fixture. This remains synthetic verification, not L2/L3/L6 evidence. Ledger main was subsequently published at aaffdb1.

Follow-up 2026-10-09 IST: confirmed Nexus services/database are not running (ports 3000/8000/5432 closed), no Ledger/Nexus API or DB credentials are configured in this environment, available RAM is 1.07 GB, Ollama endpoint is unavailable, and Docker server is unavailable. Safely cleared the stale zero-byte Nexus index lock (mtime 2026-09-29; no Nexus Git process active), committed only `.github/workflows/ledger-gate.yml`, and pushed Nexus main at 6838335. Existing Nexus application edits remain untouched. L1b cannot resume without the judge; L2/L3/L6 require real Nexus corpus/turns and configured services/secrets. No hand labels or real-source measurements were fabricated.
