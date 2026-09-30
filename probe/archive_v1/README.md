# P0 probe v1 (archived, abandoned)

- Frozen 2026-09-30T17:44:19Z (`FROZEN.v1.json`, originally `probe/FROZEN.json`, commit 5c0cc5c).
- Local judge (`ledger-judge-qwen3-4b-8k`): 660/660 calls, status ok.
- API judge (Gemini `gemini-3.8-flash`, json_schema): 1/308 calls ok, 3 `http_error` rows.
- Abandoned because the Gemini free tier (20 requests/day per project per model,
  quotaId `GenerateRequestsPerDayPerProjectPerModel-FreeTier`) could not complete the run,
  and the tier did not change after billing was enabled (429 on the free-tier metric at
  23:51 and 23:56 IST, 2026-09-30).
- No v1 score or rationale was viewed before the judge swap. `report` was never produced
  (it refuses on an incomplete run).
- v2 keeps thresholds.yaml, prompts/, data/turns.jsonl, data/labels.jsonl, LABELING.md and
  ledger_judge_probe.py byte-identical to v1; only config.yaml changes (API judge -> Groq).
  The v1 local run is therefore a replicate of the v2 local run.
- `results/calls.jsonl` and `results/check.jsonl` are kept here and are NOT committed.
