import type { CaseDetail, CaseSummary, Stats, Run, RunSummary } from "./types";
import { limit } from "./limit";

type Fetch = (url: string, init?: RequestInit) => Promise<Response>;

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function messageFor(status: number, detail: unknown): string {
  if (status === 401) return "The API key was rejected.";
  if (status === 403) return "This API key cannot review cases. Use a key issued with --role reviewer.";
  if (status === 404) return "Case not found (it may belong to another project).";
  if (status === 409) {
    const d = detail as { error?: string; state?: string; message?: string } | undefined;
    if (d?.error === "replay_input_required" || d?.error === "replay_input_not_allowed") {
      return d.message ?? "This case needs a different replay input.";
    }
    return `This case was already decided (${d?.state ?? "unknown"}). Refresh the queue.`;
  }
  if (status === 422) return "Expected behaviour and reason must not be blank.";
  return `Request failed: HTTP ${status}.`;
}

// The key is held in memory by the caller and sent only in the Authorization header.
export function makeApi(baseUrl: string, key: string, fetchImpl?: Fetch) {
  const doFetch: Fetch = fetchImpl ?? ((url, init) => globalThis.fetch(url, init));

  async function call<T>(path: string, init?: RequestInit): Promise<T> {
    let response: Response;
    try {
      response = await doFetch(baseUrl + path, {
        ...init,
        headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      });
    } catch {
      throw new ApiError(0, "Could not reach the Ledger API.");
    }
    if (!response.ok) {
      let detail: unknown;
      try {
        detail = (await response.json()).detail;
      } catch {
        detail = undefined;
      }
      throw new ApiError(response.status, messageFor(response.status, detail));
    }
    return (await response.json()) as T;
  }

  async function pages<T>(path: string, cursor: "before_id" | "after_id") {
    const items: T[] = [];
    let suffix = "";
    do {
      const page = await call<{ items: T[]; next_before_id?: number; next_after_id?: number }>(path + suffix);
      items.push(...page.items);
      const next = page[`next_${cursor}`];
      suffix = next ? `&${cursor}=${next}` : "";
    } while (suffix);
    return items;
  }

  const runSlot = limit(4);
  return {
    stats: () => call<Stats>("/v1/stats"),
    pending: () => pages<CaseSummary>("/v1/regressions?state=pending&limit=500", "after_id"),
    promoted: () => pages<CaseSummary>("/v1/regressions?state=promoted&limit=500", "after_id"),
    runs: () => pages<RunSummary>("/v1/eval-runs?limit=200", "before_id"),
    run: (id: number) => runSlot(() => call<Run>(`/v1/eval-runs/${id}`)),
    get: (id: number) => call<CaseDetail>(`/v1/regressions/${id}`),
    promote: (id: number, expected_behaviour: string, reason: string, input?: string) =>
      call<CaseDetail>(`/v1/regressions/${id}/promote`, {
        method: "POST",
        body: JSON.stringify(input === undefined ? { expected_behaviour, reason } : { expected_behaviour, reason, input }),
      }),
    discard: (id: number, reason: string) =>
      call<CaseDetail>(`/v1/regressions/${id}/discard`, { method: "POST", body: JSON.stringify({ reason }) }),
  };
}

export type Api = ReturnType<typeof makeApi>;
