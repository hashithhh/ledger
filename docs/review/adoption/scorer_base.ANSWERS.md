# scorers/base.py — answers

Run 6 Task 3 adoption aid, refreshed in run 7 Task 6 (Claude, 2026-10-04). No code was changed to write it.
Line numbers cite **branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt). Answers are in the matching `*.ANSWERS.md`:
read those only after you have tried the questions.

**C1.** The vault's non-goal: a number with no reason cannot be reviewed. Low scores become candidate cases with a
snapshot of the score (`src/ledger/cases.py:62` copies `details`; the rationale goes with it), and a human must
approve them with a written expected behaviour; a bare number would put an unexplained failure in front of the
reviewer and, once promoted, in the CI gate. Enforced by `Score` (`src/ledger/scorers/base.py:135-136`) and by
`CHECK (length(btrim(rationale)) > 0)` (`migrations/versions/0004_scores.py:29`).

**C2.** The scorer's `Score(…, details={"at": datetime})` raises `InvalidScore` at construction (`base.py:143-144`;
`details_problem` reports "datetime is not a JSON value", `:101`) inside `scorer.score(turn)`
(`src/ledger/scoring.py:89`). `InvalidScore` is a `NotScorable` (`base.py:45`), so `run_once` takes the NotScorable
branch (`src/ledger/worker.py:45-51`): the job is `dead` after **one** scorer call, `last_error = "NotScorable:
details['at']: datetime is not a JSON value"`, no score written
(`tests/test_review_scorer_base_fixes.py::test_production_handler_kills_bad_details_after_one_scorer_call`). If the
datetime came from a **judge reply** instead, `llm.py` catches it first and raises `JudgeError` (H6). On `main` the
Score is accepted, persist fails, and the job is retried `max_attempts` times (run 5 F3: 3 calls at cap 3).

**C3.** Retrying cannot help: content not stored, scorer not enabled on this worker, turn deleted
(`scoring.py:29,85,88`), and an invalid score from a deterministic scorer. A retry only spends calls and delays the
dead-letter that tells an operator what is wrong. The worker dead-letters immediately with the reason
(`worker.py:45-51`); pinned by `tests/test_queue_hardening.py:105`.

**C4.** Scores are unique on `(turn_id, scorer, scorer_version)` (`0004_scores.py:33`) and written with `ON CONFLICT
DO NOTHING` (`scoring.py:56-58`). An LLM scorer's version embeds the prompt's SHA-256 and the judge model
(`src/ledger/scorers/llm.py:96`), so a new prompt or judge gives a new version and a new row, and the old score
stays. Pinned by `tests/test_queue_hardening.py:136`.

**C5.** An LLM scorer's whole output comes from the judge; without one it can only fail at score time, every time.
`build_scorers` refuses at start-up instead (`src/ledger/scorers/__init__.py:32-35`), so a misconfigured worker fails
fast rather than dead-lettering every job. A programmatic scorer computes from stored metadata only.

**H1.** `Score.__post_init__` fires first: it runs inside the scorer, before the persist step (`base.py:135-136`;
`scoring.py:89` vs `:92-94`). The DB CHECK is reached only by a path that bypasses construction-time validation (a
rationale replaced afterwards with `object.__setattr__`, or a direct SQL insert). `apply_cold_start` rebuilds the
Score (`scoring.py:50`), so it is re-validated.

**H2.** No: `-0.0 >= 0` is true in IEEE arithmetic and in Postgres, so the CHECK accepts it and `value::text` reads
`'-0'` (run 5 F1, measured). It renders as "-0" and sign-sensitive code treats it as different. `base.py:130-131`
normalises; pinned by `tests/test_review_adversarial.py` (`test_negative_zero_is_normalised_in_score`,
`…_is_not_persisted`) and `tests/test_review_scorer_base_fixes.py::test_zero_is_always_positive_zero`.

**H3.** The old code called `math.isfinite(v)` on the int, which converts to float and raises `OverflowError: int
too large to convert to float`, an `ArithmeticError`, not the `TypeError`/`ValueError` callers expect. The branch
compares the int itself (`base.py:123-126`) and raises `InvalidScore`; pinned by
`test_out_of_range_int_is_a_value_error_never_overflow` (10**400, -(10**400), 2**1024, 10**5000).

**H4.** `ValueError` keeps the public contract: the frozen `tests/test_scorer_interface.py` and every caller catch
`(TypeError, ValueError)`, and F2's contract is "ValueError". `NotScorable` makes the existing worker branch
dead-letter it after one call (`worker.py:45-51`) with **no change to worker.py or queue.py** (owner). Only
`ValueError`: the generic branch (`worker.py:52-58`) retries a deterministic failure to the cap (run 5 F3: the scorer,
for LLM scorers the judge, called 3 times). Only `NotScorable`: callers and tests that catch `ValueError` break. Cost:
`last_error` reads "NotScorable: …" for what is a scorer bug, and the class is only correct for deterministic
origins, which is why judge-origin problems are intercepted in `llm.py` (H6, H7).

**H5.** Run 7 closed: a NUL / lone surrogate in the rationale (now `InvalidScore`, `base.py:137-140`); mutating
`details` after construction (now deep-copied, `base.py:147`); a >4300-digit integer in a judge reply escaping as a raw
`ValueError` (now a parse failure, `llm.py:77-84`). Still open: a `TypeError` (bool value, non-str rationale, non-bool
flag; `base.py:122,134,142`) is not an `InvalidScore` and is retried to the cap (the frozen
`test_low_confidence_must_be_bool` requires `TypeError`); and `object.__setattr__` on a frozen Score bypasses all checks.

**H6.** `llm.py` builds the details dict (`llm.py:122-131`), `details_problem` finds the NaN, and `llm.py:132-133` raises
`JudgeError("judge reply cannot be stored: details['usage']['total_tokens']: non-finite number (nan)…")` **before**
`Score` (`:134`). `JudgeError` is not a `NotScorable`, so `run_once` takes the generic branch (`worker.py:52-58`):
`fail` re-queues it, and with a valid next reply the job is **done at attempt 2** (2 judge calls). It must not be an
`InvalidScore` because the failure is the judge's, not deterministic: the same prompt can get a clean reply. Measured
before run 7 (scripted fake judge over HTTP, branch 2a61a17): **dead at attempt 1, 1 judge call, last_error
"NotScorable: details['usage']…"**; after: done at attempt 2; an always-bad judge dies at the cap (attempt 3) with a
`JudgeError`. Tests: `tests/test_judge_retry_semantics.py::test_bad_judge_reply_once_then_valid_succeeds_on_attempt_2`,
`::test_a_judge_that_is_always_bad_dies_at_the_attempt_cap_not_at_attempt_1`.

**H7.** The rationale is part of the judgement the judge wrote, like the score and the flag that `parse_judgement`
already validates, so an unstorable rationale is treated as a malformed judgement (`llm.py:119-120`): the in-attempt
same-prompt retry (`:111`), then `JudgeError("judge output failed strict parse twice")` (`:135`). Measured: NUL once
then valid → **done at attempt 1, 2 judge calls, parse_attempts 2**. Reply metadata (`usage`, `model`, …) is not part
of the judgement, so it goes straight to `JudgeError` and the queue's backoff (H6: attempt 2). The split is my policy
choice (run 7): judgement problems get the probe's same-prompt retry, envelope problems get the job retry.

**H8.** A frozen dataclass stops field reassignment, but `details` is a dict the caller still holds; mutating it after
validation (a scorer reusing a dict, a later `details[...] = …`) used to bypass F3 (run-6 finding 3). The copy is taken
**after** validation (`base.py:147`), so it walks at most 32 levels and a bounded number of values; cycles were already
refused at the depth bound; strings are immutable, so `deepcopy` shares them and the cost is the container count, not
the bytes. Test: `tests/test_review_scorer_base_hardening.py::test_mutating_the_original_details_does_not_change_the_score`.

**H9.** An oversized argument is the client's data, not a scorer bug: dead-lettering would lose a legitimate score
(the turn really did call a tool with invalid arguments). `programmatic.py:14-27` explains the bounds; `:62` clips each
quoted jsonschema message to 200 characters with `…[truncated N chars]`; `:85-91` keeps ≤ 100 problems and records
`problems_omitted`. Worst case ≈ 46 KB per score. The **value**, `n_calls`, `n_correct` and the scorer version stay
exact; only diagnostic text is shortened. Tests: `tests/test_programmatic_arg_cap.py` (2 MB argument; 125 bad calls).

**H10.** Programmatic dies once: `tests/test_review_scorer_base_fixes.py::test_production_handler_kills_bad_details_after_one_scorer_call`,
`tests/test_judge_retry_semantics.py::test_a_programmatic_scorer_with_an_invalid_score_still_dies_at_attempt_1`,
`tests/test_review_scorer_base_hardening.py::test_a_programmatic_scorer_with_an_unstorable_rationale_dies_at_attempt_1`.
Judge retries: the three `test_judge_retry_semantics.py` groups (in-attempt retry; attempt 2; dies at cap). All run
the production path: `scoring.build_handler` (real scorer registry, `load_turn`, persist) → `worker.run_once` →
`queue.py` on Postgres; the judge ones use a scripted fake judge served over real HTTP.
