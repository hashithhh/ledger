# L4b / L4c: dedup redesign, pre-registered before any evaluation

Written 2026-10-01, overnight run, **before** the new pair set exists and before any candidate signature
was computed on it. L4 itself (P 49.3%, R 100%, kill threshold fired) is never edited; these are new rows.
Folding stays **off by default** (ADR-017) whatever these rows show.

## 1. Why task_completion collides (diagnosis from the existing L4 cases; aggregate counts only)

From `docs/results/l4-2026-09-30.json` (204 cases, SYNTHETIC helpdesk workload, deterministic reference judge):

| Scorer / injected root | Cases | Distinct structural-v1 signatures |
|---|---|---|
| task_completion / prompt_change | 34 | 1 (`851d63e4…`) |
| task_completion / retrieval_degrade | 34 | 1 (the same `851d63e4…`) |
| task_completion / hallucination | 34 | 1 (the same `851d63e4…`) |
| groundedness / hallucination | 34 | 1 |
| path_efficiency / path_loop | 34 | 1 |
| tool_call_correctness / tool_schema_break | 34 | 1 |

task_completion pairs: 5,151; TP 1,683; FP 3,468 → P 32.7%, R 100%. All other scorers: P = R = 100%.

**Cause.** structural-v1 = failing scorer + bucketed tool-call sequence + normalised error texts (tool
errors and the scorer's `details.problems`). The three task_completion roots produce **the same tool
trace** (one `search_handbook` call, no error) and the LLM scorer records **no `details.problems`**, so
all three reduce to `{scorer: task_completion, tools: [search_handbook], errors: []}`. What differs
between them is only in the *content*: the answer (a fixed non-answer for prompt_change; altered
numbers for hallucination) and the retrieved document (the second-best one for retrieval_degrade). The
signature does not look at content at all.

## 2. Candidate signatures (deterministic, no model)

Allowed inputs: the case snapshot's `input` (question), `output` (answer), `retrieved_context`,
`tool_calls`, and the score's `scorer` and `details`. **Forbidden inputs** (label leak): anything
under `snapshot.metadata` (it holds the seeded root and `doc_id`), the trace/turn ids, and the judge's
rationale (judge-specific text). On a metadata-only snapshot every candidate reduces to structural-v1.

Definitions: *stems* = lower-cased word tokens of 4 or more letters with a trailing `s`, `ed` or `ing`
removed (the same idea as the seeded agent's ranking stems, re-implemented in the bench module);
*numbers* = `\d+` tokens.

- **S1 `structural-v2-support`** = structural-v1 parts + `answer_support` + `unsupported_numbers`.
  - `answer_support` = the share of the answer's stems found in the retrieved context, bucketed:
    `empty` (the answer has no stems), `none` (< a), `partial` (a to below b), `full` (≥ b).
  - `unsupported_numbers` = the answer contains a number the context does not.
- **S2 `structural-v2-support-relevance`** = S1 + `question_match`: the share of the question's stems
  found in the retrieved context, bucketed `low` (< c) / `high` (≥ c).

Tuning grid (train split only): a ∈ {0.2, 0.3, 0.4, 0.5}, b ∈ {0.6, 0.7, 0.8, 0.9} (a < b),
c ∈ {0.2, 0.3, 0.4, 0.5, 0.6}.

## 3. New labelled pair set (different seeds from L4)

- Same workload file (`workloads/synthetic-helpdesk.json`, 208 questions, 8 documents), same seeded
  agent code, same deterministic reference judge, same real pipeline (ingest → queue → scorers → cases)
  as L4, `store_content = true`.
- **Question split:** a question goes to *train* if `sha256("l4b-split-1:" + id)` (the first 8 hex
  digits as a fraction of 2^32) is below 0.5, else *test*. The splits share no question.
- **Injection seeds:** the agent's `affected()` is salted per split: train uses the salt `l4b-train-1`,
  test `l4b-test-1` (L4 used no salt), at rate 0.25 per kind, one workload run per kind as in L4.
- **Labels:** as in L4, true duplicate iff same injected root and same failing scorer; predicted
  duplicate iff same scorer and same signature (for L4c: same scorer and cosine ≥ τ). Pairs are formed
  within a split only.

## 4. Protocol

1. Commit this document and the L4b/L4c rows in `docs/results-ledger.md` **before** building the pair
   set.
2. Build both splits. Tune S1 and S2 on **train** only: choose the (signature, parameters) with the
   highest pairwise F1 on train. Ties go to S1 (fewer features), then to the smaller parameters.
   structural-v1 is also reported on train for reference.
3. Run the chosen signature on **test once**. That single number is **L4b**. structural-v1 on test is
   reported next to it as the untuned baseline. Re-running the test split with different parameters is
   not allowed; any later change becomes L4b2.

## 5. Pre-registered targets

| Row | Measurement | Target | Kill threshold | Degenerate guard |
|---|---|---|---|---|
| L4b | Chosen content-aware signature, pairwise over the test split, all scorers | P ≥ 90% | P < 70% | R < 50% counts as FAIL whatever P is (splitting everything buys precision) |
| L4c | Embedding challenger (section 6), same test split, one run | P ≥ 90% | P < 70% | same guard |

Recall is reported for both, as in L4.

## 6. L4c embedding challenger (only if a local embedding model can be pulled)

- Model: `nomic-embed-text` via Ollama, or another small embedding model if that name fails. The exact
  name and digest are recorded; its size is UNVERIFIED unless Ollama reports it.
- Text embedded per case: `scorer + "\n" + tool sequence (as in structural-v1) + "\n" + answer`.
  The same forbidden inputs apply (no metadata, no rationale, no ids).
- Predicted duplicate iff same scorer and cosine ≥ τ. τ is tuned on train over 0.50–0.99 in steps of
  0.01 by F1 (ties → the higher τ), then test is run once.
- If the pull fails: L4c = NOT MEASURED, with the error.

## 7. What these rows can and cannot show (written before the results)

- **Designer leak.** The candidate features were chosen *after reading how the seeded agent injects
  each fault*: a fixed non-answer string, altered numbers, the second-best document. On this workload
  they are close to guaranteed to separate the kinds. A pass shows that content features *can* split
  roots that share a tool trace **on these five synthetic kinds**; it is **not** evidence for real
  agents, real failures or a real judge.
- The labels are seeded ground truth, not hand labels. The judge is the deterministic oracle.
- A fail would be informative: if even designed features cannot reach P ≥ 70% here, structural
  signatures are a dead end for task_completion.
