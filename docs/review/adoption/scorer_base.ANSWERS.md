# scorers/base.py — answers

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 2a61a17 (run-6 Task 2)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

**C1.** The vault's non-goal: a number with no reason cannot be reviewed. Low scores become candidate cases with a
snapshot of the score (`src/ledger/cases.py:62` copies `details`; the rationale goes with it), and a human must
approve them with a written expected behaviour; a bare number would put an unexplained failure in front of the
reviewer and, once promoted, in the CI gate. Enforced by `Score` (`src/ledger/scorers/base.py:133-134`) and by
`CHECK (length(btrim(rationale)) > 0)` (`migrations/versions/0004_scores.py:29`).

**C2.** On the branch: the scorer's `Score(…, details={"at": datetime})` raises `InvalidScore` at construction
(`base.py:137-138`; `details_problem` reports "datetime is not a JSON value", `:98-99`) inside `scorer.score(turn)`
(`src/ledger/scoring.py:89`). `InvalidScore` is a `NotScorable` (`base.py:43`), so `run_once` takes the NotScorable
branch (`src/ledger/worker.py:45-51`): the job is `dead` after **one** scorer call, `last_error = "NotScorable:
details['at']: datetime is not a JSON value"`, no score written. Measured on the production path (real
`build_handler` + `run_once` + queue on Postgres): `tests/test_review_scorer_base_fixes.py`,
`test_production_handler_kills_bad_details_after_one_scorer_call`. On `main`: the Score is accepted, the persist
step fails in `Jsonb` encoding, the generic branch (`worker.py:52-58`) retries, the scorer (a judge, for LLM
scorers) is called `max_attempts` times and the job dies with a `TypeError` (run 5 F3: 3 calls at cap 3).

**C3.** Retrying cannot help: content not stored, scorer not enabled on this worker, turn deleted
(`scoring.py:29,85,88`), and now an invalid score. A retry would only spend judge calls and delay the dead-letter
that tells an operator what is wrong. The worker dead-letters immediately with the reason (`worker.py:45-51`);
pinned by `tests/test_queue_hardening.py:105`.

**C4.** Scores are unique on `(turn_id, scorer, scorer_version)` (`0004_scores.py:33`) and written with `ON CONFLICT
DO NOTHING` (`scoring.py:56-58`). An LLM scorer's version embeds the prompt's SHA-256 and the judge model
(`src/ledger/scorers/llm.py:84-86`), so a new prompt or judge gives a new version and a new row, and the old score
stays. Pinned by `tests/test_queue_hardening.py:136`.

**C5.** An LLM scorer's whole output comes from the judge; without one it can only fail at score time, every time.
`build_scorers` refuses at start-up instead (`src/ledger/scorers/__init__.py:32-35`), so a misconfigured worker fails
fast rather than dead-lettering every job. A programmatic scorer computes from stored metadata only.

**H1.** `Score.__post_init__` fires first: it runs inside the scorer, before the persist step
(`base.py:133-134`; `scoring.py:89` vs `:92-94`). The DB CHECK is reached only by a path that bypasses
construction-time validation: a `Score` whose rationale is replaced afterwards via `object.__setattr__`, or a direct
SQL insert. `apply_cold_start` rebuilds the Score (`scoring.py:50`), so it is re-validated.

**H2.** No: `-0.0 >= 0` is true in IEEE arithmetic and in Postgres, so the CHECK accepts it and `value::text` reads
`'-0'` (run 5 F1, measured). It is noise: it renders as "-0" in exports/UI, and code that tests the sign
(`math.copysign`, `str()` comparisons, some JSON consumers) treats it as a different value. `base.py:128-129`
normalises; pinned by `tests/test_review_adversarial.py` (`test_negative_zero_is_normalised_in_score`,
`…_is_not_persisted`) and `tests/test_review_scorer_base_fixes.py` (`test_zero_is_always_positive_zero`).

**H3.** The old code called `math.isfinite(v)` on the int, which converts to float and raises `OverflowError: int
too large to convert to float`, an `ArithmeticError`, not the `TypeError`/`ValueError` every caller and test expects.
The branch compares the int itself (`base.py:121-124`) and raises `InvalidScore` (a `ValueError`); pinned by
`test_out_of_range_int_is_a_value_error_never_overflow` (incl. 10**400, -(10**400), 2**1024, 10**5000).

**H4.** `ValueError` keeps the public contract (callers and the frozen tests catch `(TypeError, ValueError)`).
`NotScorable` makes the existing worker branch dead-letter it once (`worker.py:45-51`) with no change to `worker.py`
or `queue.py`. Costs: `last_error` reads "NotScorable: …" for what is really a scorer bug; and it assumes the failure
is deterministic. For programmatic scorers it is. For LLM scorers, `parse_judgement` already validates range,
rationale and flag before `Score` is built (`llm.py:29-53`), so judge randomness does not reach those checks; but
`details` contains judge-reported fields (`usage`, `model_reported`, `llm.py:109-118`), and a malformed one now
dead-letters instead of retrying with a fresh judge reply.

**H5.** (Verified 2026-10-04; listed in findings-while-writing.) (1) A rationale containing U+0000 or a lone
surrogate is accepted (`Score(0.5, "FAKE\x00…", False)`), and Postgres `text` cannot store U+0000, so persist fails
and the job retries until dead (persist failure inferred from finding S2, not run through the worker). (2) `details`
is a mutable dict: mutating it after construction bypasses F3 (`apply_cold_start` re-validates, a direct
`write_score` does not). (3) A `TypeError` (bool value, non-str rationale, non-bool flag) is not an `InvalidScore`,
so it is still retried to the cap. Also outside this module: a judge reply with a >4300-digit integer escapes
`parse_judgement` as a plain `ValueError` (`json.loads`, `llm.py:34`), which is retried.
