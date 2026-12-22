import { answers } from "../demo/recording.json";
import type { Api } from "./api";
import type { CaseDetail, Run, RunSummary, Stats } from "./types";

export function recordedApi(): Api {
  const data: Record<string, unknown> = structuredClone(answers);
  const stats = data["/v1/stats"] as Stats;
  const cases = Object.entries(data).filter(([key]) => /^\/v1\/regressions\/\d+$/.test(key))
    .map(([, value]) => value as CaseDetail).sort((a, b) => a.id - b.id);

  function get(id: number) {
    const item = cases.find(c => c.id === id);
    if (!item) throw Error("Case not found. Choose a recorded case.");
    return item;
  }

  async function decide(id: number, reason: string, expected?: string, input?: string) {
    const item = get(id);
    if (item.state !== "pending") throw Error(`This case was already decided (${item.state}). Refresh the queue.`);
    const state = expected === undefined ? "discarded" : "promoted";
    stats.cases.pending--;
    stats.cases[state]++;
    Object.assign(item, {
      state, expected_behaviour: expected ?? null, decided_by: stats.key.label,
      decided_at: new Date().toISOString(), decision_reason: reason, has_replay_input: input !== undefined,
    });
    return structuredClone(item);
  }

  return {
    stats: async () => structuredClone(stats),
    promoted: async () => structuredClone(cases.filter(c => c.state === "promoted")),
    pending: async () => structuredClone(cases.filter(c => c.state === "pending")),
    get: async id => structuredClone(get(id)),
    promote: (id, expected, reason, input) => decide(id, reason, expected, input),
    discard: (id, reason) => decide(id, reason),
    runs: async () => (data["/v1/eval-runs?limit=200"] as { items: RunSummary[] }).items,
    run: async id => data[`/v1/eval-runs/${id}`] as Run,
  };
}
