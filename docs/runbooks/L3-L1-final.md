# From frozen blind labels to the L3 and L1 final rows

Run these blocks in order in one Bash session at the root of **Ledger-l3**, branch
`l3/prep`. Only the owner works with the real inputs. Stop on any failed check.
Use the L1b local Ollama judge `ledger-judge-qwen3-4b-8k` (Qwen3 4B Q4_K_M, 8k)
at shipping temperature 0.3 throughout. Never call Groq.

[Release scope](../decisions/descope-2026-12-04.md) leaves L2, L3, L1 final and
release. L2 is separate. Leave L6, L9, L10 and stochastic L5b descoped.
Append only to [Measurements](../results-ledger.md#measurements-append-only).
Keep turns, labels, call logs and per-turn reports private. The paths for new
artifacts and the commit-message format below are operating conventions.

## 1. Commit the label digest before scoring

Confirm the [ADR-006a](../adr/006a-decomposed-task-completion-default.md)
record from **before labelling**. The owner alone labelled blind, no scorer had
seen these real turns, and none came from P0 or L1b. Check the source and date
range, the one-run and minority rules, and which decision criteria the owner
actually fixed. A missing decision cannot be backdated. The owner fixed the
bootstrap seed on 2026-12-03. Keep it at **20261203**.

```bash
set -euo pipefail
umask 077
test "$(git branch --show-current)" = l3/prep
git diff --cached --quiet
turns=probe/candidates/l3_turns.jsonl
labels=probe/candidates/l3_labels.jsonl
out=probe/candidates/l3-agreement.jsonl
test -s "$turns" && test -s "$labels" || exit 1
test ! -e "$out"
digest=$(sha256sum "$labels" | cut -d' ' -f1)
git commit --allow-empty -m "L3 labels SHA-256 $digest"
freeze=$(git rev-parse HEAD)
L3_LABELS_SHA256=$(git show -s --format=%s "$freeze" | cut -d' ' -f4)
printf '%s  %s\n' "$L3_LABELS_SHA256" "$labels" | sha256sum -c -
L3_BOOTSTRAP_SEED=20261203
echo "$freeze"
```

Allow seconds for two local hashes and one Git commit. This records only the
digest in Git. Save the commit ID and digest for L3. If already committed,
use the original pre-score commit and its digest, verify against the file and
skip the new commit. Never replace an earlier digest with a new hash after scoring.

## 2. Prepare the environment and verify the endpoint

Follow [P6](L2-L3-preflight-run6.md#p6-after-the-owner-freezes-the-labels).
Start with the L1b model available on local Ollama. The scorer reads the local
entry directly. A service default or an environment override cannot select its arm.

```bash
uv sync --frozen --extra server
uv pip install --python .venv/bin/python -r probe/requirements.txt
py=.venv/bin/python
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
"$py" - <<'PY'
import yaml
from pathlib import Path
cfg = yaml.safe_load(Path("probe/v3/config.yaml").read_bytes())
j, = [j for j in cfg["judges"] if j["name"] == "local"]
if (j["base_url"], j["model"], cfg["shipping_temperature"]) != (
    "http://localhost:11434/v1", "ledger-judge-qwen3-4b-8k", 0.3
):
    raise SystemExit("Stop and verify the frozen local judge")
print(j["model"], j["base_url"], cfg["shipping_temperature"])
PY
git rev-parse HEAD
```

Allow seconds with cached packages (see rehearsal), longer for downloads.
Only the environment is installed. Record the run commit, actual judge and
Ollama versions, hardware and temperature for both rows. The check prints
configuration only. It does not test model availability.

## 3. Score L3 once and verify completion

[The L3 runner](../../probe/l3.py) requires unique IDs, a matching turn for each
label and both boolean fields (`task_completed`, `grounded`). It checks the raw
label bytes against the committed hash, ≥50 labels and ≥10 of each task-completion
class before scoring. If short, stop before scoring and follow the earlier
balance rule. Only labelled members of the pool count.

```bash
time "$py" probe/l3.py --turns "$turns" --labels "$labels" \
  --labels-sha256 "${L3_LABELS_SHA256:?}" --seed "${L3_BOOTSTRAP_SEED:?}" --out "$out"
"$py" - "$out" "$L3_LABELS_SHA256" "$turns" <<'PY'
import hashlib, json, sys
from pathlib import Path
path, digest, turns = sys.argv[1:]
rows = [json.loads(line) for line in Path(path).read_bytes().splitlines()]
head = rows[0]
expected = dict(fixture=False, labels_sha256=digest, seed=20261203, threshold=0.5,
                turns_sha256=hashlib.sha256(Path(turns).read_bytes()).hexdigest(),
                runs_per_turn=1, bootstrap_resamples=10000, temperature=0.3)
summaries = [r for r in rows if "agreement" in r]
if (any(head.get(k) != v for k, v in expected.items()) or rows[-1] != {"complete": True}
        or {r["scorer"] for r in summaries} != {"task_completion", "groundedness"}
        or len(summaries) != 2):
    raise SystemExit("Stop — wrong or incomplete L3 report")
print(head)
for r in summaries:
    if r["agreement"]["n"] + len(r["parse_failures"]) != head["labelled"]:
        raise SystemExit("Stop — counts do not reconcile")
    print(json.dumps(r, indent=2))
PY
```

The exclusive-create JSONL at `$out` contains a header, per-turn records, two
summaries and the final completion marker. No resume switch exists. Preserve
partial output and stop for owner review if interrupted. Do not discard a run
or retry selectively. A strict parse failure after one identical retry is recorded
by ID and excluded from that scorer's statistics.

Budget **about 2–3 minutes at 50 labels** plus model load, retries and CPU
bootstrap. There are 2 × labelled count calls, one canonical call per scorer per
turn. The [L1b row](../results-ledger.md) measured 54.5 calls/min in its last
local segment and [ADR-006](../adr/006-judge-model-choice.md) measured 660 in
955 s (≈41/min) on the RTX 4050 Laptop. These give 1.8–2.4 minutes for 100 calls.
Prompt lengths and GPU clocks vary. The summary check reads one file in seconds.

## 4. Record L3

Use the six ledger columns below. Review the two summaries with the owner.
[ADR-021](../adr/021-opt-in-decomposed-task-completion.md) and the current
ADR-006a status make decomposed task completion provisional for Compose and Helm.
The library default remains original.

- **Date and Row** — actual measurement date and `L3`.
- **Value** — for each scorer give labelled count, parsed `agreement.n`, parse
  failure count and per-turn references, Spearman ρ with Fisher-z and paired
  bootstrap 95% intervals, Cohen's κ at score ≥0.5 with paired bootstrap 95%
  interval, 2×2 counts (actual rows, predicted columns, fail then pass), raw
  agreement and both pass rates. Keep undefined values and counts of undefined
  resamples visible. Keep sensitive IDs in the private evidence.
- **Conditions** — owner alone, blind, no inter-annotator agreement, real source
  and dates, balance, scorer versions, judge details from step 2, one canonical
  run each and 10,000 paired turn resamples with seed 20261203. Include the
  owner's decision and any limitations.
- **Commit and Evidence** — digest commit and run SHA, both input hashes and
  private JSONL reference. The turns hash covers the entire input pool.

The ledger target is ρ ≥0.7. For **task completion**, ρ <0.4 withdraws the
default regardless of κ. At 0.4 ≤ ρ <0.7 it stays provisional for owner review.
At ρ ≥0.7 apply the prior owner decision. ADR-006a's later joint rule also
requires κ ≥0.6 **if fixed before labelling**. Under that rule missing the κ
bar keeps the default provisional. Do not silently adopt a proposed bar or
declare acceptance with missing criteria or undefined estimates. The owner
records acceptance, restriction or withdrawal. Groundedness is reported separately.
At n=50, ρ=0.70 gives roughly 0.52–0.82 by Fisher z. Ties weaken that approximation.

Allow several minutes for manual transcription and review of both summaries.
The helper below takes seconds to insert **one** reviewed Markdown row immediately
after the last measurement, display its diff and commit only the ledger after
confirmation. Enter a single line with leading and trailing pipes, six fields
and no interior pipes within fields. Start with a clean ledger. Reuse the helper
in step 9.

```bash
record_row() {
  local ledger=docs/results-ledger.md row confirm
  git diff HEAD --quiet -- "$ledger"
  read -r -p "Paste reviewed $1 row > " row
  "$py" - "$ledger" "$1" "$row" <<'PY'
import sys
from pathlib import Path
path, name, row = sys.argv[1:]
cells = [s.strip() for s in row.split("|")]
if len(cells) != 8 or cells[0] or cells[-1] or cells[2] != name or not all(cells[1:-1]):
    raise SystemExit("Expected one complete six-column row")
p = Path(path)
data = p.read_bytes()
start = data.index(b"## Measurements (append-only)")
end = data.index(b"\n## ", start)
pos = data.index(b"\n", data.rindex(b"\n|", start, end) + 1)
nl = b"\r\n" if data[pos-1:pos] == b"\r" else b"\n"
p.write_bytes(data[:pos+1] + row.encode() + nl + data[pos+1:])
PY
  git diff --check -- "$ledger"
  git diff --unified=0 -- "$ledger"
  read -r -p "Only the intended measurement added? Type yes > " confirm
  test "$confirm" = yes
  git commit --only -m "Record $1 measurement" -- "$ledger"
}
record_row L3
```

## Owner decisions needed before L1 final

**Stop here until the design and inputs are recorded before L1 final calls.**
The [ledger](../results-ledger.md) names the noise target. ADR-021 says real
turns. Neither supplies a complete final experiment. Record when the owner saw
L3 results and any overlap. Never select turns using observed scores.

| Decision | Existing choices and limits |
|---|---|
| Which turns and labels? | Phase 2 arithmetic envisages 50. Decide whether the blind labelled real set is eligible or fresh real turns are needed. ADR-006a calls for fresh turns and new registration on a judge, prompt or turn-set change. P0's 15 and L1b's 30 synthetic turns are historical. The P0 runner requires exactly matching turn and label IDs. L1b ran without labels. |
| How many repeats? | L1 specifies ten runs at shipping temperature and three paraphrases. P0 and L1b used 10 canonical A plus 4 per paraphrase B. Confirm counts for final. The P0 CLI requires each configured count ≥2. L3's one run cannot estimate σ. |
| Which scorers and arms? | P0 runs original task completion and groundedness. The two programmatic scorers have zero repeat noise by construction. L1b compared original ARM 0 and decomposed ARM 1 on the same turns. Decide what final must cover given the L3 decision. |
| Which rule and consequence? | Preserve L1's σ ≤0.10 target and >0.25 G1 redesign threshold. ADR-006 uses the worst mean σ across A and pooled B and both scorers, AMBER between target and kill, INVALID above 10% parse failures. L1b applied per-arm rules, including the 0.15 paraphrase-mean gap cap and its own decomposed FIRE consequence. Decide which scope, aggregation, failure and gap rules apply. A changed target needs a new row. |

Owner deliberation has no repo timing estimate. The output is the owner's dated
design and input reference for the final row. **Steps 5–9 are conditional on
the existing P0 runner fitting that design.** It has no decomposed switch, arm
selector or unlabelled mode. If those are needed, stop for a separately specified
and frozen procedure. Do not substitute original scores for decomposed scores.

## 5. Validate an isolated local-only root and check Ollama

Use [the P0 CLI](../../probe/ledger_judge_probe.py) only with a **new private
directory outside the checkout**, prepared under the approved design. Never use
its default root. Supply `config.yaml` (local judge alone, actual agent model,
labeller, repeats and decoding), `thresholds.yaml`, `LABELING.md` defining both
fields, eight canonical/paraphrase files in `prompts/`, and `data/turns.jsonl`
and `data/labels.jsonl`. Each turn needs id, question, answer, source, retrieved
context and tool calls. Each label needs only id and the two booleans.
Do not change any historical input, manifest or registration.

```bash
read -r -p "Absolute path to the approved private L1 root > " L1_ROOT
probe=probe/ledger_judge_probe.py
"$py" - "$L1_ROOT" <<'PY'
import sys, yaml
from pathlib import Path
root = Path(sys.argv[1])
if not root.is_absolute() or root.resolve().is_relative_to(Path.cwd()):
    raise SystemExit("Use a separate absolute root")
if any((root / n).exists() for n in ("FROZEN.json", "results")):
    raise SystemExit("Use a fresh root")
cfg = yaml.safe_load((root / "config.yaml").read_bytes())
j, = cfg["judges"]
if (j["name"], j["base_url"], j["model"], cfg["shipping_temperature"]) != (
    "local", "http://localhost:11434/v1", "ledger-judge-qwen3-4b-8k", 0.3
) or j.get("api_key_env"):
    raise SystemExit("Local Ollama only")
print(cfg["runs"], j.get("sources"), j["constrained_decoding"])
PY
"$py" "$probe" --root "$L1_ROOT" check
```

Compare printed repeats and any source filter with the decision. Review HTTP
status, constraint and GPU warnings in `$L1_ROOT/results/check.jsonl`. Allow
seconds plus model load for one ping and possibly one constraint probe at the
rates above. No turn is scored. Keep judge conditions for the row. **Check
contacts every configured judge and report expects them all**, even if run
selects one. A mixed config is unsafe.

## 6. Freeze the approved inputs

```bash
test ! -e "$L1_ROOT/FROZEN.json"
"$py" "$probe" --root "$L1_ROOT" freeze
sha256sum "$L1_ROOT/FROZEN.json"
git rev-parse HEAD
```

Seconds for validation and hashing 13 files. Save the new root's `FROZEN.json`,
digest, UTC freeze time, turn count, code SHA and design reference. The manifest
hashes inputs with CRLF normalized to LF and records the script hash. Check
the count before scoring. Never refreeze to work around a mismatch.

## 7. Run noise measurements

```bash
time "$py" "$probe" --root "$L1_ROOT" run --judge local
```

The runner appends to `$L1_ROOT/results/calls.jsonl`. For N eligible turns,
A canonical repeats and B repeats per paraphrase, budget **2 × N × (A + 3B)**
planned calls divided by 41–54.5 calls/min. For example, 50 × 2 × 22 = 2,200
would take **40–54 minutes** before retries and stalls. Record the actual
count, elapsed time and interruptions. Exit 3 saves progress. Resume with the
same command and unchanged inputs. Completed keys include parse failures.
Exit 2 means refusal. Investigate any mismatch or script drift before continuing.

## 8. Report and inspect

```bash
time "$py" "$probe" --root "$L1_ROOT" report
"$py" - "$L1_ROOT/results/report.json" <<'PY'
import json, sys
from pathlib import Path
r = json.loads(Path(sys.argv[1]).read_bytes())
if r["script_sha256_now"] != r["script_sha256_at_freeze"]:
    raise SystemExit("Review script drift")
j = r["judges"]["local"]
for k in ("frozen_sha256", "frozen_at_utc", "http_error_records", "unreadable_log_lines", "warnings"):
    print(k, r[k])
for k in ("model", "n_turns", "gate_checks", "worst_sigma", "verdict", "scorer_verdicts", "cost"):
    print(k, j[k])
for name, s in j["scorers"].items():
    print(name, {k: s[k] for k in ("calls", "parse_failures", "calls_needing_retry",
                                   "verdict_flip_rate_A", "verdict_flip_rate_B")})
PY
```

Allow tens of seconds for local log parsing and bootstraps (see rehearsal).
No judge calls. Inspect `$L1_ROOT/results/report.md` and `report.json` privately.
Missing keys or duplicate completions block reporting. Check exclusions,
truncations, context warnings and nulls. A successful command can report
INVALID, FIRE or INSUFFICIENT DATA. Agreement against canonical means is
report-only and cannot change noise verdicts or replace L3.

## 9. Record L1 final

Allow several minutes to review two scorers and the judge summary, then seconds
for the same append and commit. Use the actual date and **L1 final**. Give
mean σ_A and mean pooled σ_B per scorer, worst σ, scorer and judge verdicts
against the recorded rules, A/B flips, parse failures / calls, retries,
truncations and limitations. Include the applicable consequence, conditions
(turn source, counts, overlap, arms, prompts, repeats, agent, judge, hardware,
temperature and elapsed time), design and code commits, freeze time and digest,
and reviewed evidence references. Make clear which arms were measured.
The only edited file is `docs/results-ledger.md`.

```bash
record_row "L1 final"
git log -1 --oneline -- docs/results-ledger.md
```

## FAKE rehearsal transcript summary

2026-12-14, code at `80a8e1e`, disposable Git repo on `l3/prep`. Ran the
Bash blocks above in sequence, substituting a temporary `tests/FAKE/` for
the candidate directory and using a dummy Measurements table. A FAKE
OpenAI-compatible WSGI server handled HTTPX requests in process at
`/v1/chat/completions` because this sandbox denied sockets. No Ollama, GPU,
network, real labels or real turns were involved. Times are for plumbing only.

For the normal L3 gates, repeated the four bundled FAKE pairs 13 times with
distinct FAKE IDs. The server returned high scores for FAKE-01 and FAKE-03
and low scores otherwise. The ordinary CLI therefore wrote `fixture=false`
even though every input and reply was FAKE. The four-turn fixture-mode
control used the original test files. L1 used those four pairs with a separate
local-only test config and unchanged copies of the P0 prompts and thresholds.

```text
1–2  Digest-only commit, SHA-256 OK. Cached uv sync and install succeeded.
     Config check printed ledger-judge-qwen3-4b-8k, localhost:11434/v1, 0.3.
3    6.47 s, 52 labelled, 104 replies, seed 20261203, complete=true.
     TC 52 parsed, 0 failures, rho 0.57735, kappa 0.5, table [[13,0],[13,26]].
     GR 52 parsed, 0 failures, rho 1, kappa 1, table [[26,0],[0,26]].
4    FAKE L3 row committed, 1 insertion.
5–6  check HTTP 200 twice, constraint honored. Froze 13 files, 4 turns.
7    1.64 s, 176/176 complete (4 x 2 x 22), 0 parse failures or truncations.
8    6.76 s, wrote report.md and report.json. Both worst sigmas 0, FAKE PASS.
9    FAKE L1 final row committed, 1 insertion. Both rows inside Measurements.
     End to end 19.22 s, 282 requests. All blocks exited 0.
Extra checks: wrong digest and four labels without fixture mode both refused.
Bundled fixture mode: 8 replies, complete=true. Repeated L1 run: 0 to go.
```

These figures test the commands only. They establish no agreement, noise
result or final design for Ledger.
