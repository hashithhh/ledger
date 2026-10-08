# ADR-020: Pin the scorer version in each regression run

Status: implemented, 2026-10-08.

A promoted case records its scorer version, but the original run snapshot copied only the scorer
name. Reproduced with a real Postgres integration test: replacing a replay score with a score from
another version still produced a passed run. This violated the same-scorer replay contract.

Migration 0010 adds a nonblank scorer_version to eval_run_cases and backfills existing snapshots from
their source cases. New runs copy it with the threshold and expected behaviour. A worker whose
version differs refuses the attempt before calling the judge; the job becomes dead and the gate
returns error (CLI exit 2). Read-side evaluation also treats a wrong-version score as an infrastructure
error, protecting against workers from an older deployment. If multiple scores exist, the pinned
version takes precedence over a newer incompatible score.

Completed historical run verdicts remain decided once. Backfill uses the current case version because
the old snapshot did not retain a separate version history. Deploy migrations before the API/worker.
A deliberate scorer upgrade requires reviewing and promoting cases under the new version; it cannot
silently compare new scores with cases established under different scoring logic.

The version identifies the implementation, prompt and configured model name. It cannot detect an
endpoint silently changing the weights behind that model name. Original v1 score identifiers also
do not encode all sampling parameters; keep judge configuration fixed when replaying those cases.

Validation: reproduction failed before the fix; snapshot immutability, worker refusal, read-side
mismatch, matching-version precedence, and migration downgrade/upgrade/backfill are integration-tested.
No target or kill threshold changed.
