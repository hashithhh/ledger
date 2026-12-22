import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

const KEY = "ldg_0123abcd_" + "0".repeat(64);
const summary = (id: number) => ({
  id,
  scorer: "path_efficiency",
  state: "pending",
  score_value: 0.25,
  threshold: 0.5,
  trace_id: `trace-${id}`,
  turn_index: 0,
  duplicates: 0,
  expected_behaviour_draft: `FAKE draft ${id}`,
  created_at: "2026-09-30T00:00:00Z",
});
const detail = (id: number) => ({
  ...summary(id),
  duplicate_ids: [],
  snapshot: {
    trace_id: `trace-${id}`,
    turn_index: 0,
    content_stored: true,
    input: `FAKE question ${id}`,
    output: "FAKE answer",
    retrieved_context: [],
    tool_calls: [],
    score: {
      scorer: "path_efficiency",
      scorer_version: "v",
      value: 0.25,
      rationale: `FAKE draft ${id}`,
      low_confidence: false,
      details: {},
    },
  },
});

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

async function openQueue(key = KEY) {
  const user = userEvent.setup();
  render(<App />);
  await user.type(screen.getByLabelText(/api key/i), key);
  await user.click(screen.getByRole("button", { name: /open queue/i }));
  return user;
}

describe("App", () => {
  it("asks for a key, reviews a case, promotes it and moves to the next", async () => {
    const calls: [string, RequestInit | undefined][] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push([url, init]);
        if (url === "/v1/stats") return json(200, { project: "test", key: { role: "full" }, cases: { pending: 2, promoted: 0 } });
        if (url.startsWith("/v1/eval-runs")) return json(200, { items: [] });
        if (url.startsWith("/v1/regressions?state=pending")) return json(200, { items: [summary(1), summary(2)] });
        if (url === "/v1/regressions/1/promote") return json(200, { ...detail(1), state: "promoted" });
        const m = url.match(/^\/v1\/regressions\/(\d+)$/);
        if (m) return json(200, detail(Number(m[1])));
        return json(404, {});
      }),
    );
    const user = await openQueue();

    const queue = await screen.findByRole("navigation", { name: /pending cases/i });
    expect(within(queue).getAllByRole("button")).toHaveLength(2);
    await user.click(within(queue).getByRole("button", { name: /#1/ }));
    expect(await screen.findByText("FAKE question 1")).toBeInTheDocument();
    expect(screen.getByLabelText(/expected behaviour/i)).toHaveValue("FAKE draft 1");

    await user.type(screen.getByLabelText(/reason/i), "FAKE: real loop");
    await user.click(screen.getByRole("button", { name: /approve as a test/i }));

    await waitFor(() => expect(within(queue).getAllByRole("button")).toHaveLength(1));
    expect(await screen.findByText("FAKE question 2")).toBeInTheDocument();
    const promote = calls.find(([u]) => u === "/v1/regressions/1/promote");
    expect(JSON.parse(promote?.[1]?.body as string)).toEqual({
      expected_behaviour: "FAKE draft 1",
      reason: "FAKE: real loop",
    });
    expect(screen.getByRole("status")).toHaveTextContent(/case #1 approved/i);
  });

  it("tells the reviewer when someone else already decided the case", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/v1/stats") return json(200, { project: "test", key: { role: "full" }, cases: { pending: 2, promoted: 0 } });
        if (url.startsWith("/v1/eval-runs")) return json(200, { items: [] });
        if (url.startsWith("/v1/regressions?state=pending")) return json(200, { items: [summary(1)] });
        if (url === "/v1/regressions/1/discard")
          return json(409, { detail: { error: "already_decided", state: "promoted" } });
        return json(200, detail(1));
      }),
    );
    const user = await openQueue();
    await user.click(await screen.findByRole("button", { name: /#1/ }));
    await screen.findByText("FAKE question 1");
    await user.type(screen.getByLabelText(/reason/i), "FAKE");
    await user.click(screen.getByRole("button", { name: /discard/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/already decided \(promoted\)/i);
  });

  it("shows a rejected key and stays on the key screen", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => json(401, { detail: "invalid or missing API key" })),
    );
    await openQueue("ldg_bad");
    expect(await screen.findByRole("alert")).toHaveTextContent(/key was rejected/i);
    expect(screen.getByLabelText(/api key/i)).toBeInTheDocument();
  });
});

it("keeps the existing message for a ci key", async () => {
  vi.stubGlobal("fetch", async () => json(403, {}));
  await openQueue("ci");
  expect(await screen.findByRole("alert")).toHaveTextContent("Use a key issued with --role reviewer.");
});

it("retries failed loads and keeps read-only keys out of the decision form", async () => {
  let attempts = 0;
  vi.stubGlobal("fetch", async (url: string) => {
    if (url === "/v1/stats") return json(200, {
      project: "desk", key: { role: "reader", label: "observer" }, cases: { pending: 1, promoted: 0 },
    });
    if (url.includes("eval-runs")) return json(200, { items: [] });
    if (url.includes("state=pending")) return attempts++ ? json(200, { items: [summary(1)] }) : json(500, {});
    return json(200, detail(1));
  });
  const user = await openQueue("reader");
  expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 500");
  await user.click(screen.getByText("Try again"));
  expect(await screen.findByText("FAKE question 1")).toBeVisible();
  expect(screen.getByText(/reviewer or full role/)).toBeVisible();
  expect(screen.queryByLabelText(/reason/i)).toBeNull();
});
