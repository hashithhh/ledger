# ADR-006a: Task-completion default on the local 4B judge — decomposed scorer

**Status: ACCEPTED, PROVISIONAL UNTIL L3 (owner, 2026-11-26).** The decomposed scorer is the task_completion
default of every shipped deployment: Docker Compose and the Helm chart set `LEDGER_TASK_COMPLETION_MODE=decomposed`
(`original` opts out). The library default (`Settings.task_completion_mode`) stays `original` for now: frozen owner tests
(`tests/test_scorer_interface.py`) and the judge-reply fixtures pin it; the owner's `scorers/base.py` rewrite flips it
with those tests. L3 confirms or withdraws it under the
criteria in the last section. Proposed 2026-10-02; until 2026-11-26 ADR-006 stood as written. Drafted from the L1b result under the rule
pre-registered in `probe/v3/PREREGISTRATION.md` §7 before any v3 judge call.

## Evidence

L1b row in `docs/results-ledger.md` (2026-10-02) and `docs/results/l1b-2026-10-02.json`. Frozen 2026-10-01T06:48:02Z
(df17324); metrics from the frozen script's own functions, matched by an independent recompute.

| Local `ledger-judge-qwen3-4b-8k`, same 30 fresh turns | σ_A | σ_B pooled | paraphrase-mean gap | parse failures | verdict |
|---|---|---|---|---|---|
| ARM 1: decomposed (5 yes/no checks, score computed by code) | 0.000 | 0.041 | 0.017 | 0/660 | **PASS** |
| ARM 0: original P0 task_completion prompts | 0.014 | 0.148 | 0.183 | 0/660 | AMBER |

Groq `openai/gpt-oss-120b` ARM 1 (the comparator): **incomplete (267/660), no verdict**.

## The pre-registered rule and its outcome

§7, local ARM 1 PASS branch, verbatim: *"the decomposed scorer ships as the task_completion default on the local 4B,
measured sigma published."* That is the rule's outcome. The AMBER branch (a *provisional* default until L3) did not
fire.

## Proposed decision (scope, exactly)

1. The **decomposed task_completion scorer** (`probe/v3/prompts/tc_decomposed.canonical.txt` and the §3 aggregation
   rule) becomes the task_completion default **on the local 4B judge only**. No other judge, model or hardware is
   covered.
2. Its measured noise is **published next to the scorer** (README and scorer docs): σ_A 0.000, σ_B 0.041,
   paraphrase-mean gap 0.017, on 30 synthetic turns, with the caveats below.
3. **Real-trace behaviour is unmeasured.** The 30 turns are synthetic and templated, produced by the deterministic
   seeded agent.
4. **L3 (blind owner labels, Spearman ρ and κ at the case threshold) is the validation still owed.** Nothing here
   says the scorer is *correct*.
5. ADR-006 (b) is unchanged: Groq is a measurement instrument only. Its L1b comparator run is incomplete.

## Provisional until L3 (section added 2026-10-02 at the owner's request; status stays PROPOSED)

If accepted, this default is **provisional until L3**, whatever the §7 PASS wording says. The owner asked for this
stricter reading on 2026-10-02. It narrows the pre-registered consequence and does not change the pre-registration
(df17324):

- **What L1b measured:** prompt-layout noise only. ARM 1 PASSED (σ_A 0.000, σ_B 0.041, gap 0.017) on **30 templated
  synthetic turns** from the deterministic seeded agent, with **no labels**. **σ is noise, not correctness**: a judge
  can be perfectly stable and consistently wrong.
- **What "provisional" means in practice:** README and scorer docs say "provisional default (noise measured on
  synthetic turns; validity not yet measured)" next to the published σ. No claim of agreement with humans is made.
- **What ends the provisional status:** L3, the owner's blind labels on ≥ 50 real turns no scorer has seen, scored
  with this scorer. Per the results ledger: ρ ≥ 0.7 confirms the default (report the 95% CI and κ at the case
  threshold). ρ < 0.4 means the scorer measures nothing, and the default is withdrawn. In between, the default stays
  provisional and the owner decides.
- **Until then:** the original task_completion prompt stays the service's implemented scorer (ADR-012). The
  decomposed scorer is not built into `src/ledger/scorers/` until this ADR is accepted.

## What L1b does not show (do not read it as validating the judge)

- σ measures **noise, not correctness**. A judge that always answers the same is perfectly stable and can be
  perfectly wrong. There are no labels for these turns (agreement not claimed).
- **PASS is weak evidence** (PREREGISTRATION §9): templated synthetic turns are easier than real ones. ARM 0
  (the P0 prompts) measured AMBER here (σ_B 0.148), against FIRE (0.305) in P0, so this turn set was easier for
  both arms. The arms are compared on the same turns only, never against P0.
- Exploratory and not pre-registered (n small, seeded fault kinds, not labels): ARM 1 scored retrieval-degrade turns
  0.00 (n 8) and prompt-change turns 0.27 (n 3), but the single hallucination-kind turn 1.00 (n 1). Whether the
  injected fault is visible in that turn's answer was not checked (UNVERIFIED); one turn proves nothing either way.

## What accepting this would require (not done)

- The service's task_completion LLM scorer still uses the canonical P0 prompt (ADR-012). Shipping the decomposed
  scorer means implementing it in `src/ledger/scorers/` with its own `scorer_version` (so no existing score is
  overwritten), parity tests against `probe/v3/` (prompt bytes, strict parse, aggregation), and publishing the σ
  values above in the README. None of this is built.
- An owner who prefers the AMBER-branch wording ("provisional until L3") given §9 can accept this ADR with that
  restriction; that would be the owner's change to the pre-registered consequence, recorded as such.

## Revisit when

- L3 runs (ρ < 0.4 on task_completion kills the scorer regardless of σ).
- A judge, prompt or turn set changes (a new pre-registration and fresh turns: §7 "no further redesign iteration").
- The Groq comparator completes, if the owner wants the stronger-judge comparison.

## What L3 must show before this ADR can be accepted (section added 2026-10-03, run 5; status stays PROPOSED)

Proposed acceptance criteria. Items marked **(owner sets)** are choices the owner fixes and commits **before any
labelling starts**, so the bar cannot move after the result is known.

1. **Turns.** n ≥ 50 **real** turns (not synthetic, not from the seeded agent), none of them in the P0 or L1b turn
   sets, and **no scorer output for them may exist before labelling**. `python -m ledger.labelling` refuses to start
   otherwise. Report n, the source (Nexus or owner usage) and the date range.
2. **Labels.** The owner's own `task_completed` labels (yes/no, criteria in `probe/LABELING.md`), made blind with
   `python -m ledger.labelling`, one labeller. Commit the labels file, or its SHA-256, **before** the scorer runs.
   Publish the limit: one labeller means no inter-annotator agreement. The Crucible C4 lesson applies: labels written
   by anyone else void L3.
3. **Balance (owner sets).** At least **10 turns of the minority label** (proposed). With fewer, κ and ρ are
   dominated by a handful of turns. If 50 turns do not reach it, label more before scoring, and record that rule.
4. **Scoring, pre-registered.** The decomposed scorer exactly as frozen in `probe/v3` (prompt bytes of
   `tc_decomposed.canonical.txt`, the §3 aggregation to {0, 0.5, 1}, strict parse with one identical retry), on the
   local `ledger-judge-qwen3-4b-8k` at shipping temperature 0.3, canonical prompt. Runs per turn **(owner sets)**:
   proposed **1**, as the service would score. If k > 1 runs are averaged, say so. Report parse failures by turn.
5. **Statistics, each reported with n:**
   - **Spearman ρ** between the scorer value (0 / 0.5 / 1) and the label (0 / 1), with a **95% CI**. Report both the
     Fisher-z interval (as the results ledger specifies) and a percentile bootstrap over turns (10,000 resamples,
     seed fixed in the pre-registration). Both variables are heavily tied, so the Fisher-z normality assumption is
     weak.
   - **Cohen's κ** on pass/fail **at the case threshold** (ADR-016: value < 0.5 = fail, so 0 = fail and 0.5 or
     1 = pass) against the label, with a **95% bootstrap CI** from the same resamples. Also report the 2×2 table,
     raw agreement and both base rates.
6. **Decision rule.** ρ thresholds are the results ledger's pre-registered L3 targets. The κ bar is proposed.
   - **Accept (provisional status ends):** ρ ≥ 0.7 **and** κ ≥ **0.6 (owner sets)**, both point estimates, with the
     CIs published next to them.
   - **Withdraw the default:** ρ < 0.4 (the ledger's kill: "scorer measures nothing"), whatever κ is.
   - **Otherwise** the default stays provisional and the owner decides, with the numbers published.
   - **Read the CI honestly:** at n = 50 a measured ρ of 0.70 has a Fisher-z 95% CI of about **0.52–0.82**. For the
     lower bound itself to reach 0.70 needs ρ ≈ **0.82** (n = 50), 0.80 (n = 80) or 0.79 (n = 100), computed
     2026-10-03. A point estimate of 0.7 at n = 50 is therefore weak evidence; say so in the result row.
7. **Record.** A new row in `docs/results-ledger.md` (L3) with every number above, the labeller, n, the seed and the
   scorer/judge versions. Then the owner accepts, restricts or rejects this ADR.

Not covered here: groundedness (ADR-006 already sets its default), and the Groq comparator (no decision depends on
it).

## Implementation update — 2026-10-08

The service now offers the frozen scorer as an explicit opt-in (ADR-021), including derived rationale,
conservative null-based confidence, and parity tests. This supersedes the earlier implementation-only
statements that it was not built. Default adoption remains PROPOSED; none of the L3 acceptance criteria
above has been claimed as met.
