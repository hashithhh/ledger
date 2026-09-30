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
