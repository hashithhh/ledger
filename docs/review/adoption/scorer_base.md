# scorers/base.py — what it must guarantee

Run 6 Task 3 adoption aid, refreshed in run 7 Task 6 (Claude, 2026-10-04). No code was changed to write it.
Line numbers cite **branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt). Answers are in the matching `*.ANSWERS.md`:
read those only after you have tried the questions.

## Guarantees and why

`Score` is the contract between every scorer (programmatic or LLM) and everything downstream: storage, case
proposal, the gate and the review UI. It must:

- **Never exist without a reason.** A score is (value, rationale, low_confidence); a blank rationale is refused
  ("no bare numbers"). A reviewer promoting a case must be able to read why.
- **Hold a clean value.** A finite number in [0, 1]; ints accepted as floats; bools refused (they are ints in
  Python); **F1/F2:** -0.0 normalised to +0.0, and an out-of-range int is a `ValueError`, never an `OverflowError`.
- **Be storable as constructed.** **F3:** `details` is validated at construction (JSON with `allow_nan=False`, string
  keys, no NUL, no lone surrogate, ≤ 32 levels, ≤ 1 MiB compact UTF-8). **Run 7:** the rationale gets the same
  NUL / lone-surrogate check, and `details` is deep-copied, so a validated Score cannot be changed afterwards.
- **Fail deterministically, once — but only for deterministic scorers.** Every `ValueError` from `Score` is an
  `InvalidScore`, which is also a `NotScorable`: the worker dead-letters the job after one scorer call. **Judge-origin
  problems must not reach that path** (a judge may answer well next time): `llm.py` checks the rationale (→ parse
  failure, same-prompt retry) and the reply metadata (→ `JudgeError`, job retried to its cap) BEFORE building the
  Score. Transient errors (network, timeouts) retry as before.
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
- H4. `InvalidScore` subclasses both `NotScorable` and `ValueError`. What does each parent buy, and what would break
  if it had only one of them?
- H5. What can still make a Score fail after construction, or be retried when it should not be? (Run 7 closed three
  of the run-6 answers to this question; which remain?)
- H6. A judge returns a valid judgement, but the reply's `usage` holds `NaN`. Trace the job on the branch: which line
  decides, which exception, on which attempt does it succeed if the next reply is fine, and why must this NOT become
  an `InvalidScore`? What happened before run 7?
- H7. A judge's rationale contains U+0000. Why is that a *parse failure* (same-prompt retry) rather than a
  `JudgeError`, and how do judge calls and job attempts differ between the two paths?
- H8. Why deep-copy `details` at construction, and why is the copy guaranteed to terminate and cheap?
- H9. `tool_call_correctness` now cuts quoted argument values to 200 characters and keeps at most 100 problems. Why
  cap there instead of letting F3's 1 MiB bound dead-letter the job, and what stays exact?
- H10. Which tests prove "programmatic dies once, judge retries", and through which code path do they run?
