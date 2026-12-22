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
  expect(screen.getAllByRole("rowheader")).toHaveLength(5);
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
  expect(await api.pending()).toHaveLength(13);
  expect(await recordedApi().pending()).toHaveLength(15);
});
