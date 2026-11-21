# Owner-recorded Linux correctness fixtures

Source: `docs/results/evidence/linux-probe-20261111/`, the owner's exploratory
loaded probe of 2026-11-11 (Amendment 5, section 2.4). The 26 files here were
copied byte-for-byte from that folder; nothing was moved or edited.
`sha256.json` records each file's SHA-256, and `tests/test_perf_linux_fixtures.py`
checks every copy against it, against the evidence original and against the
probe directory's own `SHA256SUMS`. `owner-20261016/` stays frozen.

**CORRECTNESS ONLY. These are not L8/L9/L10 evidence, a baseline, an expected
residency or a loaded-memory interval.** The probe was exploratory; its decode
rates never become B. Tests read the recorded text and use fakes; they run no
sampler, no `nvidia-smi` and no Ollama request.

| Directory | `nvidia-powerd` | Role in tests |
|---|---|---|
| `loaded-20261111T210500/` (arm 1) | active | The configuration Amendment 5 rejects: reason mask `0x24` inside decode windows, two 102 MiB samples after unload |
| `loaded-20261111T212811/` (arm 2) | stopped | The registered configuration: every decode-window sample is P0, 8001 MHz, mask `0x4` |

Files per arm:

- `gpu.csv`: the 250 ms `nvidia-smi --query-gpu` stream with eleven columns.
  Its stamps are local time (IST, UTC+05:30). `enforced.power.limit [W]` sits
  between `power.draw [W]` and `temperature.gpu`. It has no named reason-field
  columns; their CSV format is UNVERIFIED until an owner `gpu-smoke`.
- `requests.csv`, `phases.csv`: request labels with start, end and `curl` exit
  code, and phase marks, all in epoch seconds (`EPOCHREALTIME`).
- `pmon.txt`: `nvidia-smi pmon -d 1 -s um -o DT` with repeated `#` header
  pairs and `-` where no value is reported.
- `ollama-ps-0-preload.txt`, `ollama-ps-1-loaded.txt`: the seven-column
  `ollama ps` layout of 0.40.16 (`RUNNER` between `CONTEXT` and `UNTIL`).
- `api-ps-0-preload.json`, `api-ps-1-loaded.json`, `api-tags.json`,
  `api-version.json`, `ollama-version.txt`: server and client metadata.
- `hardware.csv`: the probe's eight-field hardware query. It is wider than the
  runner's five-field `HARDWARE_QUERY`; no parser claims this format.
- `state.txt`: AC, profile, timer and `nvidia-powerd` state at six checkpoints.

No value in these files is bound into a contract by a test. The registered
Linux values live in `src/ledger/perf_contract.py` and cite Amendment 5.
