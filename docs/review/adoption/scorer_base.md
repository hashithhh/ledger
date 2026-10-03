# scorers/base.py — what it must guarantee

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 2a61a17 (run-6 Task 2)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

## Guarantees and why

`Score` is the contract between every scorer (programmatic or LLM) and everything downstream: storage, case
proposal, the gate and the review UI. It must:

- **Never exist without a reason.** A score is (value, rationale, low_confidence); a blank rationale is refused
  ("no bare numbers"). A reviewer promoting a case must be able to read why.
- **Hold a clean value.** A finite number in [0, 1]; ints accepted as floats; bools refused (they are ints in
  Python); **branch policy F1/F2:** -0.0 normalised to +0.0, and an out-of-range int is a `ValueError`, never an
  `OverflowError`.
- **Be storable as constructed.** **Branch policy F3:** `details` is validated at construction (JSON with
  `allow_nan=False`, string keys, no NUL, no lone surrogate, ≤ 32 levels, ≤ 1 MiB compact UTF-8), so a score that
  exists can be persisted.
- **Fail deterministically, once.** Every `ValueError` from `Score` is an `InvalidScore`, which is also a
  `NotScorable`: the worker dead-letters the job after one scorer call (a judge is not called again for a failure
  retrying cannot fix). Transient errors (network, timeouts) still retry.
- **Let versions coexist.** The scorer's `version` is part of the score's identity, so a new prompt or judge writes
  new rows and never overwrites old ones.

## Cold questions (contract sheet 5.4)

- C1. Why is a rationale mandatory, and where in the system would a bare number do damage?
- C2. A scorer returns `details` containing a datetime. Walk through what happens to that job.
- C3. Why does "not scorable" skip the retry policy entirely?
- C4. How does the scorer version keep an old prompt's scores from being overwritten?
- C5. Why may an LLM scorer not be built without a judge, while a programmatic one may be?

## Harder questions (the score validity contract)

- H1. "No bare numbers" is enforced twice. Which check fires first for a blank rationale from a programmatic scorer,
  and is there any path where only the second one fires?
- H2. The database CHECK on `scores.value` is `value >= 0 AND value <= 1 AND value <> 'NaN'`. Does it catch -0.0?
  Why normalise it at all (F1)?
- H3. Why does `Score(10**400, …)` need the int compared *before* conversion to float (F2), and what did the old
  code raise?
- H4. `InvalidScore` subclasses both `NotScorable` and `ValueError`. What does each parent buy, and what is the cost
  of the `NotScorable` parent (think about `last_error` and about LLM scorers)?
- H5. Name three ways a `Score` can still be constructed successfully and then fail at persist, or reach the database
  in a state the validity contract does not describe.
