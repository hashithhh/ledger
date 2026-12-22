import { useState } from "react";
import { type Api, makeApi } from "./api";
import { Workspace } from "./Workspace";
import { Load } from "./components/Load";
import type { Stats } from "./types";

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

export function App({ demo }: { demo?: Api }) {
  const [session, setSession] = useState<{ api: Api; stats: Stats }>();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function open(key: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    const api = makeApi(API_BASE, key);
    try {
      setSession({ api, stats: await api.stats() });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (demo) return <>
    <aside>Recorded demo. The conversations are made up, a rule-based judge scored them, and your decisions stay in this tab.{" "}
      <a href="https://github.com/hashithhh/ledger">GitHub</a>
    </aside>
    <Load name="project" read={demo.stats}>{stats => <Workspace api={demo} stats={stats} />}</Load>
  </>;
  if (session) return <Workspace {...session} />;
  return <main className="login sheet">
    <h1>Ledger</h1>
    <KeyGate onOpen={open} error={error} />
    {busy && <p role="status">Opening project…</p>}
  </main>;
}
