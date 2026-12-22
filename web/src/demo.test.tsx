import { afterEach, it, expect } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { recordedApi } from "./demo";

afterEach(() => history.replaceState(null, "", "/"));

it("opens deep links, selects a run by keyboard and restores the run on Back", async () => {
  history.replaceState(null, "", "#/runs/6");
  const user = userEvent.setup();
  render(<App demo={recordedApi()} />);
  expect(await screen.findByText("Regressed, exit code 1")).toBeVisible();
  expect(screen.getAllByRole("rowheader")).toHaveLength(6); // five tests and the gate's own line
  expect(screen.getByRole("columnheader", { name: /PR 18: cheaper model/ })).toBeVisible();
  // All three attempts failed for the same reason, so it is shown once per test.
  expect(screen.getAllByText("Attempts 1, 2, 3")).toHaveLength(4);
  screen.getByRole("link", { name: /Run #5 PR/ }).focus();
  await user.keyboard("{Enter}");
  expect(await screen.findByText("Passed, exit code 0")).toBeVisible();
  history.back();
  expect(await screen.findByText("Regressed, exit code 1")).toBeVisible();
});

it("moves decisions between views for this session only", async () => {
  history.replaceState(null, "", "#/review/5");
  const user = userEvent.setup();
  const api = recordedApi();
  render(<App demo={api} />);
  expect(await screen.findByText("Case #5")).toBeVisible();
  expect(screen.queryByLabelText(/API key/i)).toBeNull();
  await user.type(await screen.findByLabelText(/Reason/), "Keep this example");
  await user.click(screen.getByText("Approve as a test"));
  expect(await screen.findByText("Case #6")).toBeVisible();
  await user.type(await screen.findByLabelText(/Reason/), "Duplicate");
  await user.click(screen.getByText("Discard"));
  await waitFor(() => expect(location.hash).toBe("#/review/7"));
  await user.click(screen.getByRole("link", { name: "Tests 6" }));
  expect(await screen.findByText(/Keep this example/)).toBeVisible();
  expect(screen.getByText("Not in this run")).toBeVisible();
  expect((await api.get(6)).state).toBe("discarded");
  expect(await api.pending()).toHaveLength(6);
  expect(await recordedApi().pending()).toHaveLength(8);
});

it.each(["tests", "runs"])("recovers from failed %s details", async view => {
  history.replaceState(null, "", "#/" + view);
  const api = recordedApi();
  const load = api.run;
  let fail = true;
  api.run = async id => {
    if (fail) throw Error("Gate unavailable");
    return load(id);
  };
  render(<App demo={api} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Gate unavailable");
  fail = false;
  await userEvent.setup().click(screen.getByText("Try again"));
  expect(await screen.findByText(view === "tests" ? /Latest finished run/ : /Regressed, exit/)).toBeVisible();
});

it("limits the grid to twelve runs and finds a finished result beyond them", async () => {
  const api = recordedApi();
  const finished = await api.run(6);
  const recent = Array.from({ length: 12 }, (_, i) => ({
    ...finished, id: 18 - i, state: "running" as const, finished_at: null,
  }));
  api.runs = async () => [...recent, finished];
  api.run = async id => recent.find(row => row.id === id) ?? finished;
  history.replaceState(null, "", "#/runs");
  render(<App demo={api} />);
  expect(await screen.findAllByRole("columnheader")).toHaveLength(13);
  expect(screen.getAllByRole("columnheader")[1]).toHaveTextContent("#7");
  await userEvent.setup().click(screen.getByRole("link", { name: "Tests 5" }));
  expect(await screen.findByText(/Latest finished run/)).toHaveTextContent("#6");
});
