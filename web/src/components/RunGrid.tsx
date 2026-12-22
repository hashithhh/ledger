import { useLayoutEffect, useRef } from "react";
import "../grid.css";
import type { CaseDetail, Run } from "../types";
import { question, verdicts } from "../suite";

const marks = { pass: "✓", fail: "×", error: "!", absent: "–", pending: "…" };

export function RunGrid({ tests, runs, selected }: { tests: CaseDetail[]; runs: Run[]; selected: number }) {
  const grid = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const region = grid.current;
    const current = region?.querySelector("th [aria-current]");
    const first = region?.querySelector("th");
    if (!region || !current || !first) return;
    const bounds = current.getBoundingClientRect();
    const left = first.getBoundingClientRect().right;
    const right = region.getBoundingClientRect().right;
    if (bounds.right > right) region.scrollLeft += bounds.right - right + 2;
    else if (bounds.left < left) region.scrollLeft -= left - bounds.left;
  }, [selected]);

  const columns = runs.slice().reverse().map(run => ({
    run, results: new Map(run.cases.map(c => [c.case_id, c.verdict])),
  }));
  return <>
    <p className="legend">{(Object.keys(marks) as (keyof typeof marks)[]).map(key =>
      <span key={key}><strong aria-hidden="true" className={key}>{marks[key]}</strong> {verdicts[key]}</span>)}</p>
    <div ref={grid} className="grid" tabIndex={0} role="region" aria-label="Gate history">
      <table>
        <caption>Choose a run to see its results below. Newest on the right.</caption>
        <thead><tr><th scope="col">Approved test</th>
          {columns.map(({ run }) => <th scope="col" key={run.id}>
            <a href={`#/runs/${run.id}`} aria-current={selected === run.id ? "true" : undefined}
              title={run.label ?? ""} aria-label={`Run #${run.id} ${run.label ?? ""}`}>#{run.id}</a>
          </th>)}
        </tr></thead>
        <tbody>{tests.map(test => <tr key={test.id}>
          <th scope="row">#{test.id} {question(test, runs)}</th>
          {columns.map(({ run, results }) => {
            const state = results.get(test.id) ?? "absent";
            return <td key={run.id} className={state} title={verdicts[state]}>
              <a href={`#/runs/${run.id}`} aria-label={`Run #${run.id}, ${verdicts[state]}`}>{marks[state]}</a>
            </td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
  </>;
}
