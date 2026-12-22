import type { Api } from "../api";
import { latest, question, suite, verdicts } from "../suite";
import type { CaseDetail, Run, RunSummary } from "../types";
import { Load } from "./Load";
import { RunDetail } from "./RunDetail";
import { RunGrid } from "./RunGrid";
import { Scorer } from "./Scorer";

function Tests({ cases, runs, last }: { cases: CaseDetail[]; runs: Run[]; last?: Run }) {
  const results = new Map(last?.cases.map(c => [c.case_id, c.verdict]));
  return <div className="sheet">
    <p>{last ? <>Latest finished run <a href={`#/runs/${last.id}`}>#{last.id}</a></> :
      "No finished runs yet. Run the gate to see results."}</p>
    {cases.map(test => {
      const result = results.get(test.id) ?? "absent";
      return <article className="entry" key={test.id}>
        <div className="line">
          <Scorer id={test.scorer} version={test.scorer_version} />
          {last && <strong className={result}>{verdicts[result]}</strong>}
        </div>
        <h2>#{test.id} {question(test, last ? [...runs, last] : runs)}</h2>
        <p><strong>Expected behaviour</strong> {test.expected_behaviour}</p>
        <p>Approved by <strong>{test.decided_by}</strong> {test.decided_at && new Date(test.decided_at).toLocaleString()}</p>
        <p><strong>Reason</strong> {test.decision_reason}</p>
      </article>;
    })}
  </div>;
}

export function Suite({ api, history, tests, id }: {
  api: Api; history: RunSummary[]; tests: boolean; id?: number;
}) {
  return <Load name={tests ? "tests" : "runs"} read={() => suite(api, history)}>{({ cases, runs }) => {
    if (!cases.length && (tests || !runs.length)) return <p>No approved tests. Approve a case in Review to start the suite.</p>;
    if (tests) return <Load name="latest result" read={() => latest(api, history, runs)}>
      {last => <Tests cases={cases} runs={runs} last={last} />}
    </Load>;
    if (!runs.length) return <p>No runs yet. Run the gate against your approved tests.</p>;
    const selected = id ?? runs[0].id;
    const run = runs.find(r => r.id === selected);
    return <>
      {cases.length ? <RunGrid tests={cases} runs={runs} selected={selected} /> :
        <p>No approved tests. Approve a case in Review.</p>}
      {run ? <RunDetail run={run} /> : history.some(r => r.id === selected) ?
        <Load key={selected} name="run" read={() => api.run(selected)}>{detail => <RunDetail run={detail} />}</Load> :
        <p role="alert">Run unavailable. Choose a run above.</p>}
    </>;
  }}</Load>;
}
