import type { Snapshot } from "../types";
import { Scorer } from "./Scorer";

export function TraceView({ snapshot, threshold }: { snapshot: Snapshot; threshold?: number }) {
  const { score, content_stored, content_erased, model } = snapshot;
  const calls = (content_stored ? snapshot.tool_calls : snapshot.tool_calls_meta) ?? [];
  const context = snapshot.retrieved_context ?? [];
  return <>
    {content_stored ? <>
      <h3>Question</h3>
      <p className="question">{snapshot.input}</p>
      <h3>Agent’s answer</h3>
      <p>{snapshot.output || "No answer."}</p>
    </> : <p className="warn">{content_erased
      ? "The question, answer and context were erased. The score and tool names remain."
      : "This project stores metadata only. The question, answer and context were never stored."}</p>}
    <section className="flag">
      <h3>Why it was flagged</h3>
      <Scorer id={score.scorer} version={score.scorer_version} />
      <p><strong className="fail">Score {score.value}</strong> (threshold {threshold})
        {score.low_confidence && <span className="warn"> Low confidence</span>}</p>
      <p>{score.rationale}</p>
    </section>
    <details open={calls.length <= 2 && JSON.stringify(calls).length < 320}>
      <summary>Tool calls ({calls.length})</summary>
      {!calls.length && <p>No tool calls.</p>}
      {calls.map((call, i) => <section key={i}>
        <strong>{call.name}</strong>
        {call.arguments != null && <pre>{JSON.stringify(call.arguments, null, 2)}</pre>}
        {call.result != null && <pre>{JSON.stringify(call.result, null, 2)}</pre>}
        {call.error && <span className="error">Error {String(call.error)}</span>}
      </section>)}
    </details>
    {content_stored && <details open={context.length <= 2 && context.join("").length < 240}>
      <summary>Retrieved context ({context.length})</summary>
      {!context.length && <p>No context retrieved.</p>}
      {context.map((text, i) => <p key={i}>{text}</p>)}
    </details>}
    <small>Trace {snapshot.trace_id}, turn {snapshot.turn_index}
      {model && <span title={model}>, model {model.length > 30 ? model.slice(0, 27) + "…" : model}</span>}
    </small>
  </>;
}
