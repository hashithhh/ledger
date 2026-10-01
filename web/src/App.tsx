import { useState } from "react";
import { type Api, makeApi } from "./api";
import { CaseList } from "./components/CaseList";
import { DecisionForm } from "./components/DecisionForm";
import { TraceView } from "./components/TraceView";
import type { CaseDetail, CaseSummary } from "./types";

// Same origin: the API serves this UI under /ui/, so relative paths reach it.
const API_BASE = "";

function KeyGate({ onOpen, error }: { onOpen: (key: string) => void; error: string | null }) {
  const [key, setKey] = useState("");
  return (
    <form
      className="key-gate"
      onSubmit={(e) => {
        e.preventDefault();
        if (key.trim()) onOpen(key.trim());
      }}
    >
      <label htmlFor="api-key">API key</label>
      <input id="api-key" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
      <p className="hint">Decisions are recorded under this key&apos;s label. The key stays in this tab&apos;s memory.</p>
      <button type="submit">Open queue</button>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </form>
  );
}

export function App() {
  const [api, setApi] = useState<Api | null>(null);
  const [items, setItems] = useState<CaseSummary[]>([]);
  const [selected, setSelected] = useState<CaseDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  async function open(key: string) {
    const candidate = makeApi(API_BASE, key);
    try {
      const page = await candidate.pending();
      setItems(page.items);
      setApi(candidate);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function select(id: number) {
    if (!api) return;
    try {
      setSelected(await api.get(id));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function decide(action: () => Promise<CaseDetail>, verb: string) {
    if (!api || !selected) return;
    const id = selected.id;
    setBusy(true);
    try {
      await action();
      const index = items.findIndex((c) => c.id === id);
      const remaining = items.filter((c) => c.id !== id);
      setItems(remaining);
      setStatus(`Case #${id} ${verb}.`);
      setError(null);
      const next = remaining[Math.min(index, remaining.length - 1)];
      if (next) await select(next.id);
      else setSelected(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!api) {
    return (
      <main className="app">
        <h1>Ledger review queue</h1>
        <KeyGate onOpen={open} error={error} />
      </main>
    );
  }

  return (
    <main className="app">
      <h1>Ledger review queue</h1>
      {status && (
        <p role="status" className="status">
          {status}
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="layout">
        <CaseList items={items} selectedId={selected?.id ?? null} onSelect={(id) => select(id)} />
        {selected ? (
          <div className="detail">
            <h2>Case #{selected.id}</h2>
            <TraceView snapshot={selected.snapshot} />
            <DecisionForm
              key={selected.id}
              draft={selected.expected_behaviour_draft}
              busy={busy}
              needsReplayInput={!selected.snapshot.content_stored}
              onPromote={(expected, reason, replayInput) =>
                decide(() => api.promote(selected.id, expected, reason, replayInput), "promoted")
              }
              onDiscard={(reason) => decide(() => api.discard(selected.id, reason), "discarded")}
            />
          </div>
        ) : (
          <p className="muted">Select a case to review it.</p>
        )}
      </div>
    </main>
  );
}
