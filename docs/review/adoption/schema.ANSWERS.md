# schema.py — answers

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 2a61a17 (run-6 Task 2)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

**C1.** `_Strict` sets `extra="forbid"` (`src/ledger/schema.py:77`) and `TracePayload` has no `project` field
(`:110-114`), so a body carrying `project` is a 422 (`tests/test_trace_schema.py:45`). The project is the key's
(`src/ledger/api/deps.py` → `ident.project_id`). It closes cross-tenant writes: a key for project A writing,
replaying or conflicting traces in project B.

**C2.** The fingerprint is SHA-256 over `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False,
allow_nan=False)` (`schema.py:141-148`), so dict key order is irrelevant. The second POST's INSERT hits
`ON CONFLICT (project_id, trace_id) DO NOTHING` (`src/ledger/api/ingest.py:85-89`), the stored fingerprint equals
the new one (`:91`), so the response is the same body with `Idempotent-Replay: true` (`:99-100`). Pinned by
`tests/test_ingest.py:71`. List order is NOT normalised (see identity H2).

**C3.** Currently different (`tests/test_review_schema.py:85`, `tests/test_review_schema_fixes.py:149`):
`model_dump()` keeps `int` vs `float`, and `json.dumps` writes `1` vs `1.0`. Cost of "different": a client whose
serialiser changes the spelling between sends (H3) gets a 409 on a retry. Cost of "same": the canonical form must
normalise numbers (1.0 → 1, and decide about 1e20 vs 100000000000000000000), the stored value may then differ from
the hashed one, and a real type change in a tool's arguments is invisible to idempotency.

**C4.** At validation, before any write: the branch's walker checks every string and dict key
(`schema.py:35-45`, `:47-73`) from one model validator (`:121-129`), so the request is a 422. A 500 is wrong
because the failure is the client's and deterministic: the INSERT fails inside the write transaction, the client
sees a server error, and clients are built to retry 5xx (ADR-014), so the same body is resent forever. Pinned by
`tests/test_review_schema.py:50` (failing on main, passing on the branch) and `tests/test_review_schema_fixes.py:85,94`.

**C5.** `MAX_TURNS_PER_TRACE = 200` (`schema.py:21`, used at `:114`). One request fans out to turns × scorers jobs in
one transaction (`ingest.py:107-111`), and saturation is checked before the write, so one 200-turn request at cap 1
overshot by 199 jobs (run 5, measured). Before raising it: ingest latency (p50/p95) against turns per trace, the
transaction's lock time, the saturation overshoot, and body size against the 5,000,000-byte limit
(`src/ledger/config.py:17`).

**H1.** Before the fix: (1) the fingerprint: `json.dumps(..., ensure_ascii=False)` keeps the surrogate, and
`.encode("utf-8")` then raises `UnicodeEncodeError` inside `canonical_sha256` → 500; (2) even when validation
refused something, FastAPI's default 422 handler echoes the input, and a body holding a lone surrogate (or NaN)
could not be rendered as JSON, so the 422 itself became a 500 (run 5 Task 2). Now `_string_problem`
(`schema.py:35-45`) refuses surrogates in values and keys (`:65-67`) → 422, and a `RequestValidationError` handler
in `src/ledger/api/app.py:59-64` (with `_renderable`, `:30-39`) renders the echoed values. The second part lives in
`app.py` because rendering the error response is not the schema's job. Pinned by
`tests/test_review_schema_fixes.py:76` and `:214`.

**H2.** The validator walk (`schema.py:121-129`) protects requests. `canonical_sha256` walks again (`:138-140`)
because a model can be built without validation (`model_construct()`) or mutated after it; without the second walk
such a model would fingerprint NaN as `null` (H4) silently. Both use `model_dump()` (Python objects), because
`mode="json"` has already turned NaN/Infinity into `None`, which the walker could no longer see.

**H3.** JavaScript's `JSON.stringify(1.0)` is `"1"`, while Python's `json.dumps(1.0)` is `"1.0"`. The server parses
`1` as `int` and `1.0` as `float`, so the two sends fingerprint differently and the second is a **409**
`trace_conflict` (`ingest.py:91-98`), not a replay. Within one client the spelling is stable, so retries still
replay.

**H4.** Python's JSON parser accepts the bare token `NaN`; `model_dump(mode="json")` turned it into `null`, so the
fingerprint of `{"x": NaN}` **equalled** that of `{"x": null}` (verified 2026-10-02, finding S3) and the stored value
was `null` (DB contents UNVERIFIED at the time). Worse than a 500 because it is silent: the response was a 201,
data differed from what was sent, and a later NaN payload and a null payload were treated as the same trace
(replay). Now the walker refuses non-finite floats (`schema.py:61-63`) and `canonical_sha256` refuses to
fingerprint them (`:131-140`); pinned by `tests/test_review_schema_fixes.py:103,113`.

**H5.** Indexes need not be dense (a client may number turns 0, 10, 20, or use its own step numbers), so 200 turns
does not imply indexes < 200; only storage bounds the index (`schema.py:25-31`: `turns.turn_index` is `integer`,
`0002_traces.py:55`). `expected_min_steps` is a product bound (`schema.py:28-32`): a declared shortest path above
1000 steps is not a usable baseline for `path_efficiency`. Pinned by `tests/test_review_schema_fixes.py:138`.
