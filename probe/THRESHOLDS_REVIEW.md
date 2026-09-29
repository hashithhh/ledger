# Review memo — the open choices in `thresholds.yaml`

`thresholds.yaml` is pre-registration: once a number exists it must never be edited.
Some of its values come from the vault (row L1); the rest are Claude's proposals,
marked "overrule before freeze". This memo lays out each proposed choice so the owner
can accept or overrule it in one sitting. **It changes nothing** — `thresholds.yaml`
is untouched.

*Not* under review here: `target_sigma: 0.10` and `kill_sigma: 0.25`, both from the vault
(results-ledger row L1). The run counts are not in `thresholds.yaml` at all; they live in
`config.yaml`. There, `runs.condition_a: 10` and the 3 paraphrases come from the vault
("σ of one trace × 10 runs … across 3 prompt paraphrases"), while
`runs.condition_b_per_paraphrase: 4` came from the owner's P0 prompt, not the vault.

---

## 1. Which sigma is the headline

**Chosen:** `headline_statistic: mean_per_turn_sigma_A` — for each turn, the SD of its
10 condition-A (canonical prompt) scores; then the mean of those per-turn SDs.

**Why:** the vault gives a σ target but not which σ. Condition A varies only the
sampling seed, so it isolates the thing G1 is actually about: does the judge give the
same turn the same score twice. Averaging per-turn SDs (rather than pooling all scores
into one SD) keeps genuine between-turn score differences out of the number — a probe
set that happens to span easy and hard turns would otherwise inflate σ for free.

**Alternatives:** pooled SD across all turns (simpler, but confounded by turn
difficulty); median per-turn σ (robust to one pathological turn, but hides exactly the
turn you would most want to see); max per-turn σ (very conservative, likely to fire on
n=15 noise alone).

**Cost if wrong:** mean-of-SDs is the *lenient* end of the plausible range. If a
minority of turns are wildly unstable and the rest are clean, the headline can sit under
0.10 while the judge is unusable on the turns that matter. Mitigation already in place:
the report shows per-turn σ, so read the distribution, not just the headline. If you
want the strict reading, overrule to max or to a high percentile now — not later.

---

## 2. The second check

**Chosen:** `second_check: mean_per_turn_sigma_B_pooled` — per turn, the SD of all 12
condition-B scores (3 paraphrases × 4 runs) pooled together, then the mean over turns.

**Why:** σ_B ≥ σ_A by construction, since it carries sampling noise *plus* prompt-wording
sensitivity. Pooling rather than reporting three separate per-paraphrase σs means a judge
that is internally consistent but shifts its whole scale when the prompt is reworded gets
caught — which is the failure mode that would quietly invalidate every later eval.

**Alternatives:** report σ within each paraphrase and the between-paraphrase mean shift
separately (more diagnostic, more numbers to pre-register); use the between-paraphrase
spread of means alone (isolates wording sensitivity but ignores it compounding with
sampling noise).

**Cost if wrong:** pooling conflates two distinguishable defects. If σ_B fails you will
know the judge is prompt-sensitive but not whether the fix is "pick a better wording" or
"this judge is hopeless". The report already shows both halves of that split as
report-only rows: σ between the paraphrase means (wording effect) and σ within each
paraphrase (sampling noise). They are not part of the gate; cite them in ADR-006 rather
than changing the pre-registration.

---

## 3. Verdict rule

**Chosen:** `verdict_rule: worst_of_checks_across_scorers` — the judge's verdict is the
worst of {σ_A, σ_B} × {task completion, groundedness}. Bands: PASS ≤ 0.10 < AMBER ≤ 0.25 < FIRE.

**Why:** the two scorers ship together. A judge that is stable on task completion and
noisy on groundedness is not half-usable, it is unusable for groundedness, and averaging
the two would hide that.

**Alternatives:** per-scorer verdicts, so one scorer can ship while the other is reworked
(more useful operationally, but then G1 is no longer a single gate and ADR-006 has to say
what a split verdict means).

**Cost if wrong:** worst-of is the strict choice and will occasionally kill a judge over
one scorer. Given that the whole point of P0 is to avoid building on a bad measurement,
being strict here is the cheap direction to be wrong in. If you disagree, the time to say
so is before freeze.

---

## 4. `sigma_ddof: 1`

**Chosen:** sample SD (Bessel-corrected) rather than population SD.

**Why:** the 10 runs are a sample from the judge's output distribution, not the whole
population. At n=10, ddof=1 gives a σ about 5% larger than ddof=0, so it errs toward
declaring noise.

**Alternatives:** ddof=0 (defensible if you regard the 10 runs as the object itself).

**Cost if wrong:** small and one-directional — a judge sitting within ~5% under 0.10
could be called AMBER when ddof=0 would call it PASS. Given the 0.10/0.25 bands are
themselves round numbers, this is unlikely to change a verdict on its own. The real risk
is silent inconsistency: whichever is chosen must be used in every later comparison, which
is exactly why it is pinned here.

---

## 5. `max_parse_failure_rate: 0.10` → verdict INVALID

**Chosen:** a judge whose parse-failure rate (after one retry) exceeds 10% is marked
INVALID rather than being scored on the calls that did parse.

**Why:** parse failures are not missing at random — a judge is likeliest to emit
malformed output on exactly the confusing turns where its score would also be unstable.
Computing σ only over successful parses would understate noise precisely where it matters.
INVALID says "fix the judge or the decoding constraint, then re-run", which is the honest
response.

**Alternatives:** no ceiling, with the parse rate merely reported (risks a flattering σ
from a self-selected subset); a stricter ceiling like 2% (arguably right for a judge with
constrained decoding, where *any* parse failure signals the constraint is not being
enforced); treat parse failures as score 0 (wrong — conflates "refused to answer in
format" with "judged the turn a failure", and the probe explicitly logs them as data
rather than coercing them).

**Cost if wrong:** too high a ceiling lets a flaky judge produce a clean-looking σ from a
biased subsample — the worst outcome available here. Too low wastes a probe run on a
judge that needed a `max_tokens` bump. Note the interaction with truncation: a reasoning
model whose thinking tokens eat `max_tokens` shows up as `finish_reason: length` and
parse failure, which is a config bug, not judge noise — check that before accepting an
INVALID verdict.

---

## 6. `pass_threshold: 0.5` and `agreement.score_source: condition_A_mean`

**Chosen:** a turn is predicted "pass" when the mean of its 10 condition-A scores is
≥ 0.5; that boolean is compared with the turn's blind label. For P0 the labels were
written by **Claude on the owner's instruction, not by a human** (disclosed in
`LABELING.md` and on the report), so agreement here is AI-vs-AI. It is report-only and
never enters the verdict.

**Why:** 0.5 is where the prompts' own middle anchor sits, so labeller and judge are cut at
the same place — see the definitions in `LABELING.md`, which draw the boolean at that anchor. Using the mean of 10 runs
rather than a single run measures the judge as it would actually ship if you averaged,
and keeps the agreement statistic from inheriting single-call noise.

**Alternatives:** majority vote over the 10 runs (equivalent in most cases, more robust
to one outlier run); a single run (honest about a judge that ships with n=1, and worth
reporting alongside — the call log supports computing it after the fact).

**Cost if wrong:** the mean flatters a judge that will ship at n=1. If Ledger's scorers
will call the judge once per turn, the agreement number in the report is better than
what you will get in production. Say which you intend in ADR-006.

---

## Suggested decision order

1. §3 verdict rule and §1 headline — these determine what "G1 passed" means.
2. §5 parse ceiling — cheapest to get wrong in the expensive direction.
3. §2, §4, §6 — refinements; the call log lets most of them be re-cut after the fact,
   so long as the pre-registered number stays untouched.
