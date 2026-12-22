import { describe, expect, it, vi } from "vitest";
import { ApiError, makeApi } from "./api";

const KEY = "ldg_0123abcd_" + "0".repeat(64);

function fetchReturning(status: number, body: unknown) {
  return vi.fn(
    async (_url: string, _init?: RequestInit) =>
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

describe("api", () => {
  it("sends the key only in the Authorization header", async () => {
    const f = fetchReturning(200, { items: [] });
    await makeApi("", KEY, f).pending();
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/v1/regressions?state=pending&limit=500");
    expect(url).not.toContain(KEY);
    expect(new Headers(init?.headers).get("Authorization")).toBe(`Bearer ${KEY}`);
  });

  it("posts promote and discard bodies", async () => {
    const f = fetchReturning(200, {});
    const api = makeApi("", KEY, f);
    await api.promote(3, "FAKE expected", "FAKE why");
    await api.discard(4, "FAKE no");
    expect(f.mock.calls[0][0]).toBe("/v1/regressions/3/promote");
    expect(JSON.parse(f.mock.calls[0][1]?.body as string)).toEqual({
      expected_behaviour: "FAKE expected",
      reason: "FAKE why",
    });
    expect(f.mock.calls[1][0]).toBe("/v1/regressions/4/discard");
    expect(JSON.parse(f.mock.calls[1][1]?.body as string)).toEqual({ reason: "FAKE no" });
  });

  it("turns HTTP errors into readable messages", async () => {
    await expect(makeApi("", KEY, fetchReturning(401, {})).pending()).rejects.toThrow(/key was rejected/i);
    const conflict = makeApi("", KEY, fetchReturning(409, { detail: { error: "already_decided", state: "promoted" } }));
    await expect(conflict.promote(1, "x", "y")).rejects.toThrow(/already decided \(promoted\)/i);
    await expect(conflict.promote(1, "x", "y")).rejects.toBeInstanceOf(ApiError);
  });
});

it("follows both directions until the cursor is null", async () => {
  const api = makeApi("", KEY, async url => {
    const runs = url.includes("eval-runs");
    const cursor = runs ? "before_id" : "after_id";
    const second = url.endsWith(`&${cursor}=7`);
    if (!second && url.includes("_id=")) throw Error("wrong cursor");
    return Response.json({ items: [second ? runs ? 6 : 8 : 7], [`next_${cursor}`]: second ? null : 7 });
  });
  expect(await api.pending()).toEqual([7, 8]);
  expect(await api.promoted()).toEqual([7, 8]);
  expect(await api.runs()).toEqual([7, 6]);
});

it("shares four parallel requests across run loads", async () => {
  let active = 0, peak = 0;
  const api = makeApi("", KEY, async () => {
    peak = Math.max(peak, ++active);
    await Promise.resolve();
    active--;
    return Response.json({});
  });
  await Promise.all(Array.from({ length: 13 }, (_, i) => api.run(i)));
  expect(peak).toBe(4);
});
