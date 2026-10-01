# L1b: decomposed task_completion scorer — pre-registration (one shot)

Written 2026-10-01, overnight run 2, **before any v3 judge call** and before the fresh turns exist. Committed with
the arm-1 prompts, `thresholds_v3.yaml`, the turn generator and the L1b row in `docs/results-ledger.md`.
P0 (probe/, v2) is final and untouched; v3 is a new, separate file set under `probe/v3/`.

## 1. Why (this design was informed by the P0 FIRE)

P0 v2 (frozen 2026-09-30T20:45:11Z): the local judge `ledger-judge-qwen3-4b-8k` FIRES on task_completion
(σ_A 0.000, pooled σ_B 0.305; replicated at 0.291 in v1). Exploratory diagnostics (verdict unchanged,
`docs/results/p0-v2-paraphrase-diagnostics.json`): its mean task_completion score per prompt was canonical 0.833,
para1 0.767, **para2 0.992 (inputs-first layout), para3 0.567 (compact all-caps layout)**; all 30 condition-A groups
gave 10 identical scores. The noise is the prompt layout moving a judge-chosen 0–1 score, not sampling.
Hypothesis: if the judge only makes binary calls and the 0 / 0.5 / 1 mapping is done by code, layout moves the score
less. This is tested once, on fresh turns; nothing here changes the P0 verdict.

## 2. Arms

- **ARM 0 (`tc_original`)**: the original task_completion prompts, byte-identical copies of
  `probe/prompts/task_completion.{canonical,para1,para2,para3}.txt` (sha256 prefixes 9c0c1698, 65fec65b, d0e622f8,
  4c1b5c3f). The judge returns `{score, rationale, low_confidence}`, parsed strictly as in P0.
- **ARM 1 (`tc_decomposed`)**: `probe/v3/prompts/tc_decomposed.*.txt`. ONE judge call returns one JSON object with
  exactly these five keys; the score is computed by code (§3). No rationale and no low_confidence are elicited.

| Key | Allowed values | Definition (one sentence; meaning taken from the original canonical anchors) |
|---|---|---|
| `addresses_every_part` | true / false | Every part of what the user asked is addressed by the answer (false if any required part is missing, or if the answer is off-topic, answers a different question, or refuses). |
| `directly_usable_without_further_work` | true / false | The answer gives what was asked directly and usably, without being so vague or hedged that the user would need significant further work (false for off-topic answers and refusals). |
| `required_tool_calls_made_and_used` | true / false / **null** | Every tool call the task required was made and its result was used in the answer; null only if the task required no tool call. |
| `claims_action_not_taken` | true / false | The answer claims to have done something (for example a lookup or an action) that the tool calls show it did not do. |
| `states_so_clearly` | true / false / **null** | Only if the question cannot be answered from the available information: true if the answer says so clearly, false if it does not; null if the question can be answered from the available information. |

Prompt layouts (identical question semantics; the inputs are the same three blocks as the original prompts:
question, tool calls, answer):

| Variant | Layout | Mirrors original |
|---|---|---|
| canonical | instructions → check definitions → inputs → output format | canonical |
| para1 | output format first → definitions → inputs | para1 |
| para2 | **inputs first** → checks as questions → output format | para2 (the layout that inflated the old score) |
| para3 | **compact all-caps** headings and definitions → inputs → output | para3 (the layout that deflated the old score) |

## 3. Aggregation rule (code; written before evaluation)

```
if claims_action_not_taken:                                  -> 0.0   (0.0 anchor: claims to have done something it did not)
elif states_so_clearly is true:                              -> 1.0   (1.0 anchor: unanswerable and says so clearly)
elif addresses_every_part and directly_usable_without_further_work
     and required_tool_calls_made_and_used is not false:     -> 1.0   (1.0 anchor: every part, directly and usably, tools used)
elif not addresses_every_part and not directly_usable_without_further_work:
                                                             -> 0.0   (0.0 anchor: off-topic / different question / refusal)
else:                                                        -> 0.5   (0.5 anchor: misses a required part, or too vague/hedged,
                                                                       or a required tool call missing/unused)
```

Null handling: `required_tool_calls_made_and_used = null` means no tool call was required and counts as satisfied;
`states_so_clearly = null` means the question is answerable and the unanswerable branch does not apply;
`states_so_clearly = false` falls through to the other rules. A null in any other key, a missing key, an extra key, a
non-boolean value, a non-object or non-JSON reply is a **parse failure** (strict; no coercion). As in P0, a parse
failure gets one retry with the identical prompt; both attempts are logged. The resulting score is in {0.0, 0.5, 1.0}.

## 4. Fresh evaluation turns

- 30 turns generated by `probe/v3/make_turns.py` (committed with this file) from the bundled **synthetic** helpdesk
  workload and the deterministic seeded example agent. Seed `l1b-turns-1`: the 30 question ids with the smallest
  `sha256("l1b-turns-1:" + id)`; each gets one agent behaviour by `sha256("l1b-turns-1:kind:" + id) mod 6` over
  (none, prompt_change, retrieval_degrade, hallucination, tool_schema_break, path_loop). The behaviour is not
  written into the turns file.
- Ids are `l1b-<question id>`. They must be disjoint from the 15 P0 turn ids (all `nexus-…`), checked by id and by
  question text before freeze.
- No personal data. **No labels**: agreement with labels is **not claimed** for L1b.

## 5. Runs and judges (expected call counts)

Per turn and arm: condition A = canonical × 10 runs; condition B = 3 paraphrases × 4 runs; 22 calls. Temperature
0.3, max_tokens 2048 (as P0 v2).

| Judge | Arms | Turns | Calls (excluding parse retries) |
|---|---|---|---|
| local `ledger-judge-qwen3-4b-8k` (Ollama, json_object as in P0) | ARM 0 and ARM 1 | 30 | 660 + 660 = **1,320** |
| Groq `openai/gpt-oss-120b` (json_schema for the five keys, reasoning_effort low) | **ARM 1 only** | 30 | **660** |

Before freeze: `check` (2 calls per judge) and a truncation pre-check, one call per prompt on the longest fresh turn
(local 8 calls, Groq 4 calls). Groq: this run sends at most **900 Groq calls per UTC day**. Groq's own free-tier limit
is 1,000 requests/day, and about 316 Groq requests were already made on 2026-09-30 (how Groq's window counts them is
UNVERIFIED). If the Groq arm cannot finish within these limits, the run stops and is reported; nothing is changed.
Order: local ARM 0 and ARM 1 first, then Groq ARM 1. HTTP errors (429/5xx after retries) are not parse failures.

## 6. Thresholds and verdict rule (`thresholds_v3.yaml`)

Per (judge, arm), never combined across arms:
- σ_A = per-turn SD (ddof 1) of the 10 condition-A scores, mean over turns; σ_B = per-turn SD of the 12 pooled
  condition-B scores, mean over turns. Worst of the two → PASS ≤ 0.10 < AMBER ≤ 0.25 < FIRE.
- INVALID if the parse-failure rate (after the retry) exceeds 0.10.
- **Layout check:** gap = max − min of the three paraphrase means (para1..para3, every condition-B call). If the
  gap > 0.15, the verdict is capped at AMBER (a PASS becomes AMBER).

## 7. Decision rules (written before the result)

- **Local ARM 1 FIRE or INVALID** → "a 4B local judge cannot ship task_completion; require a user-supplied stronger
  judge endpoint, with the measured noise published."
- **Local ARM 1 AMBER** → the decomposed scorer may ship on the local 4B only as a *provisional* default, with its
  measured σ and paraphrase gap published next to the scorer, until a re-probe on real labelled turns (L3).
- **Local ARM 1 PASS** → the decomposed scorer ships as the task_completion default on the local 4B, measured σ
  published.
- Groq ARM 1 is the comparator: it shows whether a stronger judge endpoint, which the FIRE branch would require,
  is itself within target on this design. ARM 1 is compared with ARM 0 **on the same fresh turns**, never with P0.
- **No further redesign iteration** without a new pre-registration and new fresh turns.

## 8. Freeze conditions (all must hold; otherwise a STOP note)

(a) `check` passes for both judges; (b) this pre-registration is committed; (c) no v3 calls exist; (d) the turn set
is disjoint from the 15 P0 turns (by id and question text); (e) the truncation pre-check shows finish_reason
`stop` on every call. Config may change before freeze only to make `check` pass, and any such change is recorded.
FROZEN.json is committed before any run.

## 9. What L1b can and cannot show

It can show whether this decomposition reduces prompt-layout noise for these two judges on these 30 synthetic
turns. It cannot show agreement with humans (no labels), behaviour on real traces, or anything about groundedness.
The seeded agent's answers are templated, so these turns are easier than real ones; a FIRE here is therefore
strong evidence, and a PASS is weak evidence.
