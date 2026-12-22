# C review findings for the owner rewrites — 2026-10-02

Source: the five `tests/test_review_*.py` files, **run for the first time on 2026-10-02 ~04:5xZ** (full suite: 15
failed / 503 passed / 0 skipped; `scripts/owner_check.py all`: identity PASS, schema FAIL 9, ingest FAIL 3, queue
PASS, scorer_base PASS after a non-owner fix). Every **frozen** owner test passed. Organised per owner module:
the failing assertion, the input that triggers it, and what to check. **No replacement code**: the owner decides
and writes the fix. The tests were not edited.

---

## schema.py (9 failing review cases)

### S1. Integer wider than the database column → HTTP 500 (2 cases)
- **Assertion**: `test_integer_beyond_the_database_column_is_rejected_not_500[turn_index]` and `[expected_min_steps]`
  expect a 4xx and no trace written; got **500 Internal Server Error**.
- **Input**: one turn with `turn_index` = 2^31 (2,147,483,648), or `expected_min_steps` = 2^31.
- **What to check**: the schema accepts any non-negative / positive int, but the database column is a 32-bit
  integer, so the insert overflows inside the write transaction. Decide the upper bound (the trace cap is 200 turns;
  is a turn index ≥ 200 meaningful?) and where it is enforced (schema validation → 422). The frozen tests do not pin
  an upper bound.

### S2. NUL character in any stored string → HTTP 500 (4 cases)
- **Assertion**: `test_nul_character_is_rejected_not_500[input|output|metadata_value|tool_argument]` expect a 4xx;
  got **500**.
- **Input**: the string `"FAKE\u0000x"` as the turn's `input`, its `output`, a `metadata` value, or a tool-call
  argument value.
- **What to check**: Postgres `text` and `jsonb` cannot hold U+0000, so the insert fails after validation passed.
  Decide reject (422) vs strip/escape, and apply it to every free-text and free-JSON field, nested values included.

### S3. NaN / Infinity in free-form JSON are accepted and silently become `null` (2 cases)
- **Assertion**: `test_non_finite_number_in_arguments_is_rejected_not_500[NaN|Infinity]` expect a 4xx; got **201**.
- **Input**: a tool-call `arguments` object containing the bare JSON tokens `NaN` or `Infinity` (accepted by Python's
  JSON parser, not valid JSON).
- **Verified in-process (2026-10-02)**: `model_dump(mode="json")` turns both into `null`, and the canonical
  fingerprint of the NaN payload **equals** that of the same payload with `null`. So the stored value differs from
  what the client sent, and a NaN payload and a null payload are treated as the same trace (replay). What the database
  row holds was not queried (UNVERIFIED: expected `null`).
- **What to check**: reject non-finite numbers in free-form fields (and in the fingerprint), or document the coercion.
  Either way, the fingerprint must not equate different payloads silently.

### S4. A positive-infinite duration passes validation (1 case)
- **Assertion**: `test_non_finite_or_negative_duration_is_a_validation_error[inf]` expects `ValidationError`; **did
  not raise**. (`nan` and `-1.0` in the same test **are** rejected.)
- **Input**: a tool call with `duration_ms = float("inf")`.
- **What to check**: the duration bound rejects negatives and NaN but not +∞. Decide a finite upper bound.

---

## api/ingest.py (3 failing review cases): policy question, root cause NOT in ingest.py

### I1. Lenient bearer parsing accepts whitespace-mangled keys and a lowercase scheme
- **Assertions**: `test_mangled_keys_are_401[<lambda>0]` (key + `"\n"`), `[<lambda>2]` (`" "` + key) and
  `test_wrong_scheme_is_401[bearer {k}]` (lowercase `bearer`) expect **401**; got **201**.
- **Where**: `src/ledger/api/deps.py:11-16` (non-owner). It lower-cases the scheme and `strip()`s the token
  **deliberately**. The key itself must still match exactly. The other five mangles (upper-cased key, changed last
  character, `LDG_` prefix, empty, all-zero key) are 401 as expected.
- **Assessment**: HTTP treats the auth scheme as case-insensitive (RFC 7235) and surrounding whitespace as not part of
  the field value (RFC 7230), so the current behaviour is defensible. The C tests encode a stricter policy. This is
  **a policy decision, not a defect**: either accept the leniency (then those three test cases should change, which
  is the owner's call; they were not edited) or make the parser strict.

---

## queue.py, identity.py: no failing review case
- identity: 29/29 (frozen 8 tests + review 7 tests, parametrised).
- queue: 23/23 (frozen queue + hardening + review).

## scorers/base.py: no failing case after a NON-owner fix
- The 3 cases `test_scorer_always_returns_a_valid_score[... -tool_call_correctness]` (unknown schema type,
  unresolvable remote `$ref`, dangling local `$ref`) failed because `tool_call_correctness`
  (`src/ledger/scorers/programmatic.py`, **non-owner**) caught only `SchemaError`. Fixed in commit 84531c9 with
  regression test `tests/test_programmatic_bad_schema.py`. `base.py` was not touched.
- The review cases that **pin current behaviour as a decision** (all pass) still need the owner's yes/no:
  `-0.0` accepted and ints coerced; `details` not checked for JSON-serialisability (a bad value fails only at
  persist, then retries until dead).

## Not covered by any test yet (from the section-G checklist; no finding claimed)
NFC/NFD project names (pinned as "not normalised" only); `max_attempts = 1` (pinned, passes); saturation overshoot
bound (pinned for counter = 429s, passes); metadata-only project + LLM scorer enqueues nothing (not pinned).
