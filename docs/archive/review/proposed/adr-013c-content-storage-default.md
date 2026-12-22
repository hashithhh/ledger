# ADR-013c (proposed): the content-storage default, given L5c

**Status: PROPOSED (Claude, 2026-10-03, run 5 Task 5a). Not accepted. The owner decides.** ADR-013 (content
storage off by default, owner decision 2026-09-30) and ADR-013b (option B, accepted 2026-10-01) stand unchanged
until the owner says otherwise. Changing the default would also contradict the vault's security boundary
("trace payloads metadata-only by default"), so the vault would need the same edit.

## What was measured

- **L5c** (2026-10-02, `docs/results/l5c-2026-10-02.json`): on a project with content storage **off**, the gate
  caught **1 of 5** injected regression kinds. Only `path_loop` was caught, and the result matched the prediction
  written before the run. The four kinds it did **not** detect:
  1. `prompt_change`: the answer changes, which only content scorers can see.
  2. `tool_schema_break`: arguments are not stored, so the schema check is skipped and no case is even proposed.
  3. `retrieval_degrade`: retrieved context is not stored, so groundedness cannot run.
  4. `hallucination`: same as 3, plus the answer is not stored.
- **L5** (2026-09-30): the same five kinds with content **on**: **5/5** caught.
- Both were run on the deterministic seeded agent with a simulated reviewer and a deterministic reference judge.
  L5c used no judge. Neither run says anything about real agents or real judges.
- Structural fact (code, not measurement): with content off, ingest enqueues **no LLM scorer jobs**
  (`api/ingest.py`, verified again in run 5, Task 4). A default install therefore never computes task completion
  or groundedness.

## The proposal under evaluation

> Default **ON** for self-hosted installs, with a **redaction hook**. **OFF** stays available as a documented
> degraded mode that names the four undetected kinds.

### What ON buys
- The gate's detection on the measured kinds goes from 1/5 to 5/5. That is the L5 vs L5c difference, on synthetic,
  deterministic data only.
- Both LLM scorers run. ADR-006/006a are about these scorers; with content off, nothing they decide is ever used.
- No reviewer-supplied replay input is needed (ADR-013b's workaround exists only because of the off default).

### What ON costs (the privacy trade-off, stated plainly)
- The Ledger database would then hold **every question, answer, retrieved document and tool argument/result** an
  agent sends. For a support or research agent this is routinely personal data, and can include credentials pasted by
  users or returned by tools.
- **Ledger has no deletion or retention mechanism.** No delete endpoint, purge job or TTL exists in `src/ledger`
  (searched 2026-10-03), and `audit_log` is append-only by trigger. Content stored today is kept indefinitely unless
  an operator deletes rows by hand in SQL.
- **The redaction hook does not exist.** Nothing in the client, adapters or ingest redacts anything (searched
  2026-10-03). Even when built, redaction is best-effort: pattern-based redaction misses free-text personal data (names,
  addresses, health details) and anything novel. A hook reduces exposure but does not make storage safe.
- Self-hosting keeps the data with the operator, but backups, database dumps and support bundles then carry it too.
- Content stored at rest is as safe as the operator's Postgres. Ledger adds no encryption at rest.

### What OFF costs
- A default install detects only regressions visible in metadata: tool names, error flags, durations, declared
  schemas and step counts. Measured: 1 of 5 kinds.
- LLM scorers never run, so the published judge-reliability work (L1, L1b, ADR-006/006a) does not apply to a
  default install.
- Promotion needs a reviewer-typed replay input (ADR-013b), and the server cannot check it matches the original.

## Evaluation

Conditions under which "default ON" would be defensible. None of them holds today:

| Condition | Status (2026-10-03) |
|---|---|
| A redaction hook exists, runs **client-side** (content redacted before it leaves the agent's process), with tests and a documented list of what it does and does not catch | **missing** |
| A retention setting and a delete path (per trace, per project, and by age), audited | **missing** |
| The operator chooses at install time, and the choice is visible: the admin CLI prints the project's mode on create, and `/v1/stats` reports it | partly: the CLI prints `store_content=` on create |
| The README names the data stored, the retention behaviour and the redaction limits | **missing** (the README states the default only) |

**Recommendation (mine; the owner decides):**
1. **Keep OFF as the default now.** That honours ADR-013, the vault, and the fact that two of the four conditions
   above are unbuilt. Switching the default before deletion exists would store personal data with no way to remove it.
2. **Make OFF a named degraded mode in the README.** The text is below. It costs no code.
3. **Build the redaction hook (client-side) and retention/delete first.** Then re-run L5 on a content-on project
   whose traces passed through the hook, and only then revisit the default with this ADR. Each needs its own design
   and tests. The OWNER-REWRITE modules would be touched only if ingest itself redacts; a client-side hook avoids that.
4. An installer-time prompt or an explicit `--store-content` choice in the quick start would also do, without
   changing the code default. The README quick start already passes `--store-content`.

## What the README must say either way

**If OFF stays the default** (proposed wording):

> **Content storage is off by default (ADR-013).** A project created without `--store-content` keeps metadata only:
> tool names, error flags, durations and declared schemas. In that mode Ledger runs **no LLM scorers**, and the gate
> can only catch regressions visible in metadata. Measured on synthetic data (L5c), it caught **1 of 5** injected
> regression kinds (a repeated-tool loop). It **did not detect** a prompt change, a broken tool-argument schema,
> degraded retrieval or a hallucinated answer. Promoting a case in this mode needs a reviewer-supplied replay input
> (ADR-013b). Turn content storage on per project only if you accept that Ledger then stores questions, answers,
> retrieved documents and tool arguments, **with no built-in deletion or retention**.

**If ON becomes the default** (only after the conditions above), the README must say at minimum:

> Ledger stores the full content of every turn you send (questions, answers, retrieved documents, tool arguments and
> results) in your Postgres. The redaction hook removes <documented list> before data leaves your process and does
> **not** catch <documented gaps>. Stored content is kept until <retention rule>, and deleted by <command>. To store
> metadata only, create the project with `--metadata-only`; then the gate catches only <measured list>.

## Not verified
Real agents and real judges in either mode (L5/L5c are deterministic and synthetic); how often real traces contain
personal data; any redaction approach's recall (nothing is built).
