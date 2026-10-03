# Findings noticed while writing the adoption aid (findings only, no fixes)

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 2a61a17 (run-6 Task 2)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

Each: input → expected → actual, with how it was checked. None was fixed. Owner modules are marked (owner).

1. **(owner: schema.py / ingest.py) Turn order in the `turns` array changes the fingerprint.** Input: the same trace
   resent with its turns listed in another order (identical turn ids). Expected (arguably): replay, since ingest sorts
   turns by index anyway (`api/ingest.py:123`). Actual: different fingerprint (`schema.py:141-147` sorts dict keys,
   not lists) → **409**. Checked in-process 2026-10-04 (`canonical_sha256` differs). Policy question, not
   necessarily a bug: a client that reorders on retry is unusual.
2. **(owner: scorers/base.py) `rationale` is not checked for U+0000 or lone surrogates.** Input:
   `Score(0.5, "FAKE\x00r", False)` and `Score(0.5, "FAKE\ud800", False)`. Expected (by the F3 reasoning): refused at
   construction. Actual: accepted (checked 2026-10-04). Postgres `text` cannot hold U+0000 (finding S2), so the
   persist step would fail and retry to the cap; that last step was inferred, not run through the worker.
3. **(owner: scorers/base.py) `details` can be mutated after validation.** Input: `d = {}; s = Score(0.5, "r",
   False, d); d["x"] = object()`. Expected: the validated value is what gets stored. Actual: `s.details` now holds the
   object (checked 2026-10-04); a direct `write_score` would fail at persist and be retried.
4. **(owner: scorers/base.py; my policy choice) TypeErrors from `Score` are still retried.** A bool value, a non-str
   rationale or a non-bool flag raises plain `TypeError` (required by the frozen `test_low_confidence_must_be_bool`),
   which the worker retries to the cap although it is as deterministic as an `InvalidScore`.
5. **(non-owner: scorers/llm.py) A judge reply with an integer over 4300 digits escapes `parse_judgement`.** Input:
   reply content `{"score": 1000…(5001 digits), "rationale": "r", "low_confidence": false}`. Expected: `(None, error)`
   like every other malformed reply (one same-prompt retry, then `JudgeError`). Actual: `ValueError: Exceeds the limit
   (4300 digits) for integer string conversion` raised from `json.loads` (`llm.py:34` catches only
   `JSONDecodeError`). Checked 2026-10-04. Effect: a generic retry instead of the parse-retry path. Low impact.
6. **(non-owner: scorers/programmatic.py) `tool_call_correctness` echoes argument values into `details.problems` and
   the rationale, unbounded.** Each problem embeds the first jsonschema error message, which quotes the offending
   value; a turn with large invalid arguments produces equally large details/rationale (served by `/v1/turns`). With
   F3's 1 MiB bound such a score is now dead-lettered (deterministically) instead of stored. Read from code
   (`programmatic.py:45-55`); not measured.
7. **(non-owner: labelling.py) Docstring vs code on where scorer output is searched.** Docstring: "under the turns
   file's parent directory". Code: `turns_path.resolve().parent.parent` (`labelling.py:59`), i.e. the grandparent.
   Wider than documented (safer), but the doc is wrong. Task 6 has more on labelling.
