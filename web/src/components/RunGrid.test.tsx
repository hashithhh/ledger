import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { CaseDetail, Run } from "../types";
import { RunGrid } from "./RunGrid";

it("names every outcome and orders columns from oldest to newest", () => {
  const tests = [{ id: 1, snapshot: { input: "Question" } }] as CaseDetail[];
  const runs = ["pending", "error", "fail", "pass", null].map((verdict, i) => ({
    id: 5 - i, cases: verdict ? [{ case_id: 1, verdict }] : [],
  })) as Run[];
  render(<RunGrid tests={tests} runs={runs} selected={3} />);
  expect(screen.getByRole("rowheader")).toHaveTextContent("Question");
  expect(screen.getAllByRole("cell").map(cell => cell.title)).toEqual([
    "Not in this run", "Pass", "Fail", "Error", "Pending",
  ]);
  expect(screen.getByRole("link", { name: "Run #3, Fail" })).toHaveAttribute("href", "#/runs/3");
});
