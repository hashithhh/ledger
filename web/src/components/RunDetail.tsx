import type { Run, RunCase } from "../types";

const outcomes = { passed: "Passed, exit code 0", regressed: "Regressed, exit code 1",
  error: "Error, exit code 2", running: "Running" };

function Failure({ item }: { item: RunCase }) {
  return <section className="entry">
    <h3>Test #{item.case_id} {item.verdict === "error" ? "could not be scored" : "failed"}</h3>
    <p className="question">{item.input ?? "Question unavailable."}</p>
    <p><strong>Expected behaviour</strong> {item.expected_behaviour ?? "Unavailable"}</p>
    {item.reason && <p>{item.reason}</p>}
    {item.attempts.filter(a => !a.passed && a.status !== "pending").map(a =>
      <p key={a.attempt}><strong>Attempt {a.attempt}</strong> {a.value == null ? "No score" :
        `Score ${a.value} (threshold ${item.threshold})`}.{" "}
        {a.status === "scorer_version_mismatch" && "Scorer version changed. "}
        {a.agent_error || a.rationale || "Scoring failed. Check the worker logs."}</p>)}
  </section>;
}

export function RunDetail({ run }: { run: Run }) {
  const { passed, failed, error, pending } = run.summary;
  return <article className="sheet" aria-live="polite">
    <h2>Run #{run.id} {run.label}</h2>
    <small>{new Date(run.finished_at ?? run.created_at).toLocaleString()}</small>
    <h3 className={run.state}>{outcomes[run.state]}</h3>
    <p>{passed} passed, {failed} failed, {error} errors, {pending} pending</p>
    <small>Each test needs {run.min_passes} passing attempts out of {run.k}.</small>
    {run.cases.filter(c => c.verdict === "fail" || c.verdict === "error")
      .map(c => <Failure key={c.case_id} item={c} />)}
    {run.state === "running" && <p>Refresh to check for new results.</p>}
  </article>;
}
