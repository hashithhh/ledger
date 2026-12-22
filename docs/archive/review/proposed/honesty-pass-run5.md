# Honesty pass (run 5, Task 8): claims not backed by a measured row

**Status: PROPOSED, not applied (Claude, 2026-10-03).** Exact wording changes are in
`honesty-pass-run5.patch` next to this file (`git apply --check` passes on main 1fd7ba5; regenerated after the run-5 ledger rows). Apply with
`git apply docs/review/proposed/honesty-pass-run5.patch` if accepted. Read: `README.md`, `docs/results-ledger.md`,
`pyproject.toml` (description).

Already correct, kept: the README names the prior art first (Langfuse, Braintrust, LangSmith, MLflow, Phoenix,
Weave, Opik); L4 and L4c failures and L5c's 1/5 are stated in the measurements table and "What is not shown"; the
pyproject description no longer claims dedup; "production" appears only about prior art, about the absence of
production traffic, and as a non-goal.

## Flags (claim → why it is not supported → proposed change)

| # | Where | Claim | Evidence against / missing | Patch |
|---|---|---|---|---|
| 1 | README intro | "makes that loop **trustworthy**" | Trustworthiness of scores is unmeasured: L3 (agreement with human labels) not run; L1 fired its kill threshold for task completion; L1b is noise on synthetic turns only | "aims to make that loop **auditable and measured**" |
| 2 | README intro | "a CI gate blocks merges that reintroduce a promoted failure (shown locally on synthetic data, L5 …)" | True only with content storage **on**. With the **default** (off), L5c caught 1 of 5 | names L5 5/5 (content on) **and** L5c 1/5 (default) in the sentence |
| 3 | README intro | "every turn is scored with a rationale and a confidence flag" | With the default (metadata-only), no LLM scorer runs; only programmatic scores exist | "every score carries a rationale and a confidence flag" |
| 4 | README prior-art table, dedup row | Ledger's claim: "Candidate" | Ledger ships **no** dedup: folding is off (ADR-017) after L4 and L4c fired; L4b passed only with a designer leak | "**Not shipped**" + the reasons |
| 5 | README prior-art table, judge row | capability "Judge reliability published **and used as a gate**", Ledger's claim "Candidate" | Ledger publishes **noise** (σ), not reliability/validity (L3 not run); **no code uses σ or any reliability figure as a gate** (searched `src/ledger`, 2026-10-03) | "**Partly**": noise published, validity unmeasured, not used as a gate |
| 6 | README, GitHub Actions paragraph | "never run on GitHub (no remote yet; action versions UNVERIFIED)" | Stale: the repo was pushed on 2026-10-02 and its own CI ran (run 37000555947); the node20 actions ran with a Node-24 warning. The gate Action still never ran | updated sentence |
| 7 | README measurements, L2 row | "not run" | Still true; a synthetic dry run now exists (not counted) | adds the dry run, labelled not counted |
| 8 | README measurements, L6 row; "What is not shown" | "needs real CI" / "CI has never run" | Stale and ambiguous: CI has run, but L6 is the **gate's** wall-clock, which has not | clarifies L6 = gate wall-clock |
| 9 | README "What is not shown" | (missing) | CI on `main` is red (12 review findings in owner modules; CI run 37000555947 shows them); no deletion/retention path exists | two new bullets |
| 10 | pyproject description | "merge-gating CI" | The gate never ran in real CI; validated only on synthetic data | "a CI gate command (validated on synthetic data only)" |
| 11 | results ledger, L1b row | quotes "the decomposed scorer ships as the task_completion default" | Not acted on: ADR-006a PROPOSED, provisional until L3, scorer not built. The ledger is append-only, so the patch **appends** a clarification row and edits nothing | appended status row |

## Flagged but not changed (cannot be fixed by wording, or not mine to verify)

- Results ledger header: "copied **verbatim** from the vault … before any number exists". Not re-verified this run:
  the vault was not opened (read-only, owner's).
- README prior-art table: "From a documentation sweep of 11 tools on 2026-09-29": the absence findings
  ("not found") rest on that sweep; not re-checked (the patch marks the judge row's absence as UNVERIFIED, as the
  dedup row already does).
- README "Load" row: 67.2 req/s etc. on one run, one host. It is labelled "no target" and states hardware in the
  ledger. Fine, but n = 1.
- README "its tests pass (10 tests, full suite 2026-10-02)" for ADR-013b: true on 2026-10-02 (run-5 Task 1 main
  suite includes them, passing).
