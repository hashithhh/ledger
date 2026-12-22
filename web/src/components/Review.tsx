import { useState } from "react";
import type { Api } from "../api";
import type { CaseSummary, CaseDetail } from "../types";
import { CaseList } from "./CaseList";
import { Load } from "./Load";
import { TraceView } from "./TraceView";
import { DecisionForm } from "./DecisionForm";

export function Review({ api, initial, id, writable, onDecision }: {
  api: Api;
  initial: CaseSummary[];
  id?: number;
  writable: boolean;
  onDecision: (item: CaseDetail) => void;
}) {
  const [items, setItems] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const selected = items.find(c => c.id === id) ?? items[0];

  async function decide(request: Promise<CaseDetail>) {
    const hash = location.hash;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const item = await request;
      onDecision(item);
      const index = items.findIndex(c => c.id === item.id);
      const remaining = items.filter(c => c.id !== item.id);
      setItems(remaining);
      setMessage(`Case #${item.id} ${item.state === "promoted" ? "approved" : "discarded"}.`);
      const next = remaining[index] ?? remaining[0];
      if (location.hash === hash) location.replace(next ? `#/review/${next.id}` : "#/review");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <>
    {message && <p role="status" className="pass">{message}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    <div className="layout">
      <CaseList items={items} selectedId={selected?.id ?? null}
        onSelect={value => { location.hash = `/review/${value}`; }} />
      {selected && <article className="sheet">
        {id && id !== selected.id && <p>Case #{id} is no longer pending. Showing the first case.</p>}
        <h2>Case #{selected.id}</h2>
        <Load key={selected.id} name="case" read={() => api.get(selected.id)}>{item => <>
          <TraceView snapshot={item.snapshot} threshold={item.threshold} />
          {item.state !== "pending" ? <p>This case has been decided. Refresh the queue.</p> :
            writable && <DecisionForm draft={item.expected_behaviour_draft} busy={busy}
              needsReplayInput={!item.snapshot.content_stored}
              onPromote={(expected, reason, input) => decide(api.promote(item.id, expected, reason, input))}
              onDiscard={reason => decide(api.discard(item.id, reason))} />}
        </>}</Load>
      </article>}
    </div>
  </>;
}
