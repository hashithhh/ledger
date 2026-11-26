# ADR-021: Make the frozen L1b scorer available as an explicit opt-in

Status: implementation choice, 2026-10-08. **Superseded in part (2026-11-26):** ADR-006a was accepted provisionally
(until L3), so Compose and the Helm chart now default to `decomposed` and `original` is the opt-out (the library default stays
`original` until the owner's scorer rewrite). Scorer-version pinning (ADR-020)
still applies: promoted cases scored under `original` need `LEDGER_TASK_COMPLETION_MODE=original` on the worker
to be replayed. The text below describes the 2026-10-08 state.

The local decomposed arm passed L1b's noise criteria on 30 synthetic turns. That is evidence about
noise, not correctness. Expose the measured implementation without making a human-validity claim:
LEDGER_TASK_COMPLETION_MODE=decomposed selects it for the existing task_completion dimension.
The original mode remains available and remains the configuration default; Compose still enables
only programmatic scorers unless the operator configures a judge.

The canonical prompt is copied byte-for-byte from probe/v3. Strict parsing and the score aggregation
match the frozen implementation for all 72 valid combinations. One malformed response gets one
identical-prompt retry; two failures raise JudgeError for the existing queue retry policy.
Oversized JSON integers are parse failures, matching the service's existing parser hardening.

Rationale is derived from all five checks, and the checks are retained in score details. The service
conservatively marks a score low_confidence if either nullable check is null, unlike the probe's
always-false flag. Null means not applicable in the rubric, so this is a conservative display flag,
not a calibrated probability. The cold-start guard still applies. This flag does not alter the
frozen numeric score.

The distinct v2-decomposed version includes prompt hash and judge model. ADR-020 prevents an old
case from being silently replayed with this new implementation. No frozen probe files, experiment
thresholds, or historical measurements are changed. L1 final on real turns and L3 remain unmeasured.
