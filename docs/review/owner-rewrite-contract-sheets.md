# Owner rewrite contract sheets (H6) — 2026-10-02

One sheet per OWNER-REWRITE module. Written from the **existing** acceptance tests, the ADRs and the
section-G review in `BUILD_STATE.md`, all read-only. **No code, no pseudo-code, no replacement implementation**:
the owner writes these modules. Section 3 of each sheet lists the C review tests (`tests/test_review_*.py`).
Those tests were **written but not run** (Phase 2 was blocked at the memory gate), so **no C finding exists yet**.
Each C test is listed as the question it will answer.

---

## 1. `src/ledger/identity.py` — turn identity

**1.1 Contract asserted by the existing tests (`tests/test_identity.py`, 8 tests)**
- The id is exactly 64 lowercase hexadecimal characters.
- The same (project, trace id, turn index) always gives the same id.
- Changing any one of the three inputs changes the id: another project, another trace id, another index.
- No two different input triples collide when characters could migrate across a field boundary. The tests pin
  a colon or a pipe moved from the end of the project into the start of the trace id; plain concatenation ("ab"+"c"
  vs "a"+"bc"); trace-id digits bleeding into the index ("b1", 0 vs "b", 10); and a NUL byte moved across the boundary.
- Non-ASCII names are hashed as their UTF-8 bytes, and an accented name differs from its unaccented spelling.
- The turn index must be a genuine non-negative integer. Minus one, a boolean, a float, a numeric string and
  "nothing" are all refused.
- Project and trace id must be non-empty strings. Empty, missing and numeric values are refused.
- One golden value for ("demo", "trace-1", 0) is frozen. Changing it re-identifies every stored turn.

**1.2 Edge cases and hazards**
- **Separator collisions**: any scheme that joins fields with a character can collide when that character
  appears inside a field. The tests demand an unambiguous encoding; think about why length information removes the
  ambiguity.
- **Type coercion**: a boolean is an integer subtype in Python, so "True" must not silently become index 1.
- **Unicode normalisation**: the same visible name in NFC and NFD gives different bytes, so different ids. Decide
  and document this.
- **Callers pass the project NAME**, not its numeric id (ingest and eval runs). A rename would change every future
  id.
- The golden vector, the L7 result and every idempotent replay depend on this function never changing silently.

**1.3 C review tests (not run; questions they will answer)**
format + determinism over many random inputs; no collisions across thousands of distinct triples; boundary shifts
change the id; the index changes the id; only a real int is accepted; **Unicode normalisation is NOT applied**
(NFC ≠ NFD is pinned as current behaviour); a lone surrogate raises a value error rather than crashing differently.

**1.4 Explain it cold**
1. Why does the test with ("b1", 0) vs ("b", 10) exist, and which naive design fails it?
2. What breaks downstream if the golden vector changes, and what would a safe migration need?
3. Why reject `True` as a turn index when Python treats it as 1?
4. Should "café" in NFC and NFD be the same project? What does the current design say, and what would you choose?
5. Why hash the project name rather than the project's database id, and what does that cost?

---

## 2. `src/ledger/schema.py` — trace payload, turn, tool call, tool spec

**2.1 Contract asserted by the existing tests (`tests/test_trace_schema.py`, 12 tests)**
- A minimal payload (a trace id and one turn with one named tool call) is valid.
- Optional fields default to "absent" for input and output, to empty lists for retrieved context, tool calls and
  declared tools, and to empty mappings for metadata.
- A `project` field sent by the client is rejected: the project comes from the API key only.
- Unknown fields are rejected everywhere (no silent extras).
- The trace id has a restricted character set and length limit. Bad forms are refused, and the valid forms listed in
  the test are accepted unchanged.
- A trace needs at least one turn and at most 200.
- Turn indexes are non-negative and unique within a trace.
- A tool call needs a name.
- A declared tool carries a JSON-schema-shaped parameter description, kept as given.
- The expected minimum number of steps is optional and, when present, positive.
- The canonical fingerprint is stable and ignores the key order of the input, but changes when content changes.

**2.2 Edge cases and hazards**
- **The fingerprint is the idempotency key's partner.** Anything that makes two "same" payloads hash differently
  turns a replay into a 409. Anything that makes two different payloads hash the same silently drops data.
- **Type coercion inside free-form fields** (arguments, results, metadata): 1 and 1.0, explicit defaults vs
  omitted fields, non-finite numbers (NaN, Infinity) and how the JSON encoder treats them.
- **Database limits the schema does not know**: integers wider than the column, NUL characters that Postgres text
  cannot store. These should be validation errors (422), not server errors (500).
- No per-field size caps exist beyond the request-body limit (413).
- **No bare numbers** applies to scores, not to traces. The trace schema is about faithful capture.

**2.3 C review tests (not run; questions they will answer)**
an integer beyond the database column is a 422, not a 500; a NUL character is a 422, not a 500; a non-finite number
in arguments is a 422, not a 500; a non-finite or negative duration is a validation error; the fingerprint
distinguishes int from float arguments; the fingerprint is equal for explicit defaults vs omitted fields; SQL-like
text is stored verbatim.

**2.4 Explain it cold**
1. Why must `project` never come from the body, and what attack does that close?
2. Two clients send the same trace with keys in different orders. Walk through why that is a replay, not a conflict.
3. Should `{"n": 1}` and `{"n": 1.0}` be the same trace? What does each answer cost?
4. Where should a NUL byte be caught, and why is a 500 the wrong answer?
5. Why 200 turns, and what in the system would you measure before raising it?

---

## 3. `src/ledger/api/ingest.py` — POST /v1/traces

**3.1 Contract asserted by the existing tests (`tests/test_ingest.py`, 17 tests)**
- A first POST creates the trace and its turns and answers 201 with the trace id, the turn ids and the count.
- The same payload again creates nothing new and returns a byte-identical body, marked as a replay.
- Key order in the body does not break idempotency.
- A different payload under the same trace id is a 409 conflict and changes nothing.
- Concurrent identical posts create exactly one trace. With concurrent conflicting posts, one wins and the rest
  conflict.
- Malformed bodies and invalid JSON are 422 and write nothing.
- A missing, malformed, unknown or revoked key is 401.
- A body over the limit is 413 and writes nothing.
- Projects are isolated: one project's key never sees or collides with another's traces.
- Ingest enqueues exactly one job per turn per enabled scorer.
- At the saturation limit a NEW trace is refused with 429, the refusal is counted, and nothing is written; a replay
  is still answered when saturated.
- The stats endpoint needs a key.
- A metadata-only project stores no question, answer, context or tool arguments, only tool names, error flags
  and durations.

**3.2 Edge cases and hazards**
- **Idempotency under retry**: a client that times out and retries must get the same answer whether or not the
  first attempt landed. The unique constraint, not a prior read, is what makes concurrent duplicates safe.
- **The saturation check is not atomic with the write** (ADR-010: a soft bound). Know the size of the overshoot.
- The reject counter must survive the 429 response (transaction boundaries).
- A replay after the project's content flag changed: same fingerprint, so a replay, but the stored rows follow the
  old flag.
- The metadata-only test checks stored content, **not** which jobs were enqueued (a gap noted in section G).

**3.3 C review tests (not run; questions they will answer)**
many concurrent identical posts give one trace and identical responses; the saturation counter equals the number of
429s under concurrency; the API key is stored hashed only; mangled keys are 401; a wrong auth scheme is 401; the body
limit boundary (exactly at and one byte over); malformed bodies are 422; a conflicting payload with a different turn
count is 409.

**3.4 Explain it cold**
1. Two identical POSTs arrive at the same millisecond. Which database mechanism guarantees one trace, and what
   does the loser see?
2. Why is a replay answered even when the system is saturated?
3. Why 201 (not 200) on a replay, and who decided that?
4. What exactly is written in one transaction, and what breaks if the jobs are enqueued in a second one?
5. A metadata-only project enables an LLM scorer. What should be enqueued, and what do the tests currently prove?

---

## 4. `src/ledger/queue.py` — claim, complete, fail, dead, reap, enqueue, backlog

**4.1 Contract asserted by the existing tests (`tests/test_queue.py`, 8 tests; `tests/test_queue_hardening.py`, 8,
not owner-frozen)**
- Claiming from an empty queue returns nothing.
- A claim leases exactly one job to the named worker: it becomes running, holds the worker's name and has its
  attempt count incremented to one.
- Claims are first-in, first-out.
- A job whose retry time has not arrived is not claimable.
- A row locked by another open transaction is skipped, not waited on.
- Completing a job requires holding its current lease.
- Concurrent claimers never receive the same job.
- Enqueueing the same (turn, scorer) twice adds nothing.
- Hardening (2.1): an expired lease is reclaimed and the stale worker is fenced; after the attempt cap the job is
  dead with its error kept; backoff doubles; a final-attempt expiry is reaped to dead; a "not scorable" job dies
  at once; a stale worker racing a reclaim cannot double-score; score writes are idempotent; a failed persist
  leaves no partial score.

**4.2 Edge cases and hazards**
- **SKIP LOCKED + visibility timeout**: skipping locked rows gives concurrency, and the timeout gives recovery from
  crashed workers. Together they allow a slow live worker to lose its lease. Fencing (worker name + attempt count)
  is what prevents a double write.
- **Retry cap**: a job on its final attempt whose lease expires must go to dead (reap), never back to claimable.
  Claim and reap conditions must not overlap.
- Reclaimed old jobs jump ahead of newer ones (FIFO by id): intended or not?
- The backlog counts zombie leases until reap runs, and ingest saturation reads the backlog.
- A cap of one attempt; zero or negative backoff; duplicate turn ids within one enqueue call.
- All times come from the database clock, not the worker's.

**4.3 C review tests (not run; questions they will answer)**
many concurrent claimers claim each job exactly once; retry cap then dead-letter; a single-attempt job dies on its
first failure; a killed worker is fenced after reclaim; a final-attempt zombie counts in the backlog until reaped;
enqueue deduplicates within one call; double delivery writes one score.

**4.4 Explain it cold**
1. Why SKIP LOCKED and not plain FOR UPDATE? What happens to throughput and to fairness?
2. A worker is paused for 400 s mid-job and then resumes. Trace every state change and explain why no second score
   appears.
3. Why must reap and claim never select the same row?
4. What does the attempt count protect against that the worker name alone does not?
5. L7 killed 98 workers mid-job with 0 lost and 0 double-scored. Which three properties of this module made that
   true?

---

## 5. `src/ledger/scorers/base.py` — Score, TurnView, NotScorable, Scorer

**5.1 Contract asserted by the existing tests (`tests/test_scorer_interface.py`, 10 tests)**
- A score's value is a number in [0, 1]; integers are accepted as their float value; out-of-range values and
  non-numbers (including booleans) are refused.
- A score must carry a non-empty rationale (**no bare numbers**).
- The low-confidence flag must be a real boolean.
- Registered scorer names are unique, lowercase and safe to use as job identifiers.
- Every scorer is a Scorer and declares a non-empty version and whether it needs stored content.
- Every scorer returns a Score whose value is in range and whose rationale is non-blank.
- Building scorers builds only the enabled ones. LLM scorers refuse to build without a judge; an unknown scorer
  name is refused.

**5.2 Edge cases and hazards**
- **No bare numbers** is enforced twice: by the Score type and by a database CHECK. Know which one fires first.
- Negative zero, integer coercion, NaN and infinity at the boundary of "finite in [0, 1]".
- `details` is free-form. A value that cannot be serialised fails only when the score is persisted, and the queue
  then retries it until it is dead.
- "Not scorable" must never be retried, because retrying cannot help (content absent, scorer disabled).
- The scorer version is part of a score's identity: a new version is a new row, never an overwrite.
- The content-needs map used by ingest must equal each scorer's own declaration.

**5.3 C review tests (not run; questions they will answer)**
a scorer always returns a valid score; bad values are refused; a bad rationale or flag is refused; negative zero is
accepted and ints are coerced (pinned as current behaviour); **`details` serialisability is not validated** by the
Score type (pinned as current behaviour, for the owner to decide).

**5.4 Explain it cold**
1. Why is a rationale mandatory, and where in the system would a bare number do damage?
2. A scorer returns `details` containing a datetime. Walk through what happens to that job.
3. Why does "not scorable" skip the retry policy entirely?
4. How does the scorer version keep an old prompt's scores from being overwritten?
5. Why may an LLM scorer not be built without a judge, while a programmatic one may be?
