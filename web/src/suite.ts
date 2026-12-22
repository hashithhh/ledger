import type { Api } from "./api";
import { limit } from "./limit";
import type { CaseDetail, Run, RunSummary } from "./types";

export async function suite(api: Api, history: RunSummary[]) {
  const slot = limit(4);
  const tests = api.promoted().then(rows => Promise.all(rows.map(row => slot(() => api.get(row.id)))));
  const recent = Promise.all(history.slice(0, 12).map(row => api.run(row.id)));
  const [cases, runs] = await Promise.all([tests, recent]);
  return { cases, runs };
}

export async function latest(api: Api, history: RunSummary[], recent: Run[]) {
  const finished = recent.find(run => run.state !== "running");
  if (finished) return finished;
  // Reading a running entry can finalize its verdict.
  for (let i = recent.length; i < history.length; i += 4) {
    const batch = await Promise.all(history.slice(i, i + 4).map(row => api.run(row.id)));
    const done = batch.find(run => run.state !== "running");
    if (done) return done;
  }
}

export function question(test: CaseDetail, runs: Run[]) {
  if (test.snapshot.input) return test.snapshot.input;
  for (const run of runs) {
    const input = run.cases.find(c => c.case_id === test.id)?.input;
    if (input) return input;
  }
  return test.has_replay_input ? "Replay question hidden by the API." : "Question unavailable.";
}

export const verdicts = {
  pass: "Pass", fail: "Fail", error: "Error", absent: "Not in this run", pending: "Pending",
};

export function when(time: string) {
  return new Date(time).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
