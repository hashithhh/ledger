# ADR-006a: Task-completion default on the local 4B judge — decomposed scorer

**Status: PROPOSED (2026-10-02). The owner decides acceptance.** Amends nothing yet: ADR-006 (Accepted 2026-10-01)
stays as written until the owner accepts or rejects this. Drafted from the L1b result under the rule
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
