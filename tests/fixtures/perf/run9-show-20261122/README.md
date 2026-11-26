# Run 9 `/api/show` exports (modelfile PARAMETER order)

Two `/api/show` responses for `ledger-judge-qwen3-4b-8k` from the owner machine
(Ollama 0.40.16, model digest `814d45e7...`), copied byte-for-byte from the
owner's gitignored `scratchpad/run9/`:

| File | Source | SHA-256 of the file |
|---|---|---|
| `show-v2.json` | `scratchpad/run9/show-v2.json`, read for the v2 re-pin | `09f5f8b8e6f8f70bc64948b9844be0f938e654d3f039fea5cd1fccf309c65458` |
| `show-now-20261122.json` | `scratchpad/run9/show-now-20261122.json`, read after L8 session 1 attempt `L8-session1-20261122T110725541774Z` | `c9e9665df066efc79c48100c01d40aa9c1c23462023eebd995850522b6c55aba` |

They differ only in `modelfile`, and its lines are the same multiset:
`PARAMETER top_k 20` and `PARAMETER top_p 0.8` sit at lines 54-55 in the first
and 59-60 in the second. With the PR #28 hash they give the v2 pin `323b2fce...`
and the observed `d75b8814...`; `tests/test_perf_model_export.py` checks both,
the file hashes above, and that the current hash gives them one value.

**CORRECTNESS ONLY, not L8/L9/L10 evidence.** Tests read the recorded JSON and
make no Ollama request.
