import { useEffect, useState } from "react";
import type { Api } from "./api";
import type { RunSummary, Stats } from "./types";
import { Failure, Load } from "./components/Load";
import { Review } from "./components/Review";
import { Suite } from "./components/Suite";

function route() {
  const match = /^#\/(review|tests|runs)(?:\/(\d+))?$/.exec(location.hash);
  return { view: match?.[1] ?? "review", id: match?.[2] ? Number(match[2]) : undefined };
}

export function Workspace({ api, stats }: { api: Api; stats: Stats }) {
  const [{ view, id }, navigate] = useState(route);
  const [counts, setCounts] = useState(stats.cases);
  const [runs, setRuns] = useState<RunSummary[]>();
  const [error, setError] = useState("");
  const [revision, refresh] = useState(0);
  const { label, role } = stats.key;
  const writable = role === "full" || role === "reviewer";

  useEffect(() => {
    const change = () => navigate(route());
    if (!location.hash) history.replaceState(null, "", "#/review");
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);

  useEffect(() => {
    let active = true;
    api.runs().then(rows => active && setRuns(rows), e => active && setError(e.message));
    return () => { active = false; };
  }, [api, revision]);

  const views = { Review: counts.pending, Tests: counts.promoted, Runs: runs?.length ?? "…" };
  return <>
    <header>
      <div className="line">
        <div className="brand">Ledger <span>{stats.project}</span></div>
        <small>Key <strong>{label}</strong> ({role})</small>
      </div>
      <nav aria-label="Views">{Object.entries(views).map(([name, count]) =>
        <a key={name} href={`#/${name.toLowerCase()}`} aria-current={view === name.toLowerCase() ? "page" : undefined}>
          {name} <span>{count}</span>
        </a>)}</nav>
    </header>
    <main>
      <h1>{view === "review" ? "Review" : view === "tests" ? "Tests" : "Runs"}</h1>
      {!writable && <p>Read only. Decisions require the reviewer or full role.</p>}
      {error && <Failure message={`Could not load run history. ${error}`}
        retry={() => { setError(""); refresh(n => n + 1); }} />}
      {view === "review" ?
        <Load name="pending cases" read={api.pending}>{items =>
          <Review api={api} initial={items} id={id} writable={writable}
            onDecision={item => setCounts(c => ({ ...c, pending: Math.max(0, c.pending - 1),
              promoted: c.promoted + Number(item.state === "promoted") }))} />
        }</Load> :
        runs ? <Suite key={view} api={api} history={runs} tests={view === "tests"} id={id} /> :
        !error && <p role="status">Loading runs…</p>}
    </main>
  </>;
}
