import type { Snapshot, ToolCall } from "../types";

// Everything here is rendered as text: React escapes it, and nothing uses dangerouslySetInnerHTML.

function ToolCalls({ calls }: { calls: ToolCall[] }) {
  if (calls.length === 0) return <p className="muted">No tool calls.</p>;
  return (
    <ol className="tool-calls">
      {calls.map((call, i) => (
        <li key={i}>
          <code>{call.name}</code>
          {call.arguments !== undefined && <pre>{JSON.stringify(call.arguments, null, 2)}</pre>}
          {call.error ? (
            <span className="error">error: {typeof call.error === "string" ? call.error : "yes"}</span>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

export function TraceView({ snapshot }: { snapshot: Snapshot }) {
  const { score } = snapshot;
  return (
    <article className="trace-view">
      <p className="where">
        trace {snapshot.trace_id}, turn {snapshot.turn_index}
        {snapshot.model ? ` · model ${snapshot.model}` : ""}
      </p>

      <section>
        <h3>Failing score</h3>
        <p>
          <code>{score.scorer}</code> scored <strong>{score.value}</strong>{" "}
          {score.low_confidence && <span className="badge warn">low confidence</span>}
        </p>
        <p className="rationale">{score.rationale}</p>
      </section>

      {snapshot.content_stored ? (
        <>
          <section>
            <h3>Question</h3>
            <p className="content">{snapshot.input ?? ""}</p>
          </section>
          <section>
            <h3>Retrieved context</h3>
            {(snapshot.retrieved_context ?? []).length === 0 ? (
              <p className="muted">No context retrieved.</p>
            ) : (
              <ol>
                {(snapshot.retrieved_context ?? []).map((c, i) => (
                  <li key={i} className="content">
                    {c}
                  </li>
                ))}
              </ol>
            )}
          </section>
          <section>
            <h3>Tool calls</h3>
            <ToolCalls calls={snapshot.tool_calls ?? []} />
          </section>
          <section>
            <h3>Answer</h3>
            <p className="content">{snapshot.output ?? ""}</p>
          </section>
        </>
      ) : (
        <section>
          <p className="notice">
            {snapshot.content_erased
              ? "The question, answer and context were erased (ADR-025). The score and the tool names are kept."
              : "This project stores metadata only (ADR-013): the question, answer and context were never stored."}
          </p>
          <h3>Tool calls</h3>
          <ToolCalls calls={snapshot.tool_calls_meta ?? []} />
        </section>
      )}
    </article>
  );
}
