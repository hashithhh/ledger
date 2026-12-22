import { when } from "../suite";
import type { Run, RunCase } from "../types";

const outcomes = { passed: "Passed, exit code 0", regressed: "Regressed, exit code 1",
  error: "Error, exit code 2", running: "Running" };

/** Attempts that failed for the same reason are listed once. */
function reasons(item: RunCase) {
  const groups = new Map<string, number[]>();
  for (const a of item.attempts) {
    if (a.passed || a.status === "pending") continue;
    const score = a.value == null ? "No score" : `Score ${a.value} (threshold ${item.threshold})`;
    const mismatch = a.status === "scorer_version_mismatch" ? "Scorer version changed. " : "";
    const text = `${score}. ${mismatch}${a.agent_error || a.rationale || "Scoring failed. Check the worker logs."}`;
    groups.set(text, [...(groups.get(text) ?? []), a.attempt]);
  }
  return [...groups];
}

function Failure({ item }: { item: RunCase }) {
  return <section className="entry">
    <h3>Test #{item.case_id} {item.verdict === "error" ? "could not be scored" : "failed"}</h3>
    <p className="question">{item.input ?? "Question unavailable."}</p>
    <p><strong>Expected behaviour</strong> {item.expected_behaviour ?? "Unavailable"}</p>
    {item.reason && <p>{item.reason}</p>}
    {reasons(item).map(([text, attempts]) => <p key={text}>
      <strong>{attempts.length > 1 ? "Attempts" : "Attempt"} {attempts.join(", ")}</strong> {text}</p>)}
  </section>;
}

export function RunDetail({ run }: { run: Run }) {
  const { passed, failed, error, pending } = run.summary;
  return <article className="sheet" aria-live="polite">
    <h2>Run #{run.id} {run.label}</h2>
    <small>{when(run.finished_at ?? run.created_at)}</small>
    <h3 className={run.state}>{outcomes[run.state]}</h3>
    <p>{passed} passed, {failed} failed, {error} errors, {pending} pending</p>
    <small>Each test needs {run.min_passes} passing attempts out of {run.k}.</small>
    {run.cases.filter(c => c.verdict === "fail" || c.verdict === "error")
      .map(c => <Failure key={c.case_id} item={c} />)}
    {run.state === "running" && <p>Refresh to check for new results.</p>}
  </article>;
}
