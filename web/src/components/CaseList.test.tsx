import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CaseSummary } from "../types";
import { CaseList } from "./CaseList";

const item = (id: number, duplicates = 0): CaseSummary => ({
  id,
  scorer: "path_efficiency",
  state: "pending",
  score_value: 0.25,
  threshold: 0.5,
  trace_id: `trace-${id}`,
  turn_index: 0,
  duplicates,
  expected_behaviour_draft: "FAKE draft",
  created_at: "2026-09-30T00:00:00Z",
});

describe("CaseList", () => {
  it("lists pending cases with score, threshold and folded duplicates", () => {
    render(<CaseList items={[item(1, 2), item(2)]} selectedId={null} onSelect={vi.fn()} />);
    const rows = screen.getAllByRole("button");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("#1");
    expect(rows[0]).toHaveTextContent("Path length");
    expect(rows[0]).toHaveTextContent("0.25 < 0.5");
    expect(rows[0]).toHaveTextContent("+2 duplicates");
    expect(rows[1]).not.toHaveTextContent("duplicates");
  });

  it("shows the question, or where the case came from when no question is stored", () => {
    const asked = { ...item(1), input: "How long is the return window?" };
    render(<CaseList items={[asked, item(2)]} selectedId={null} onSelect={vi.fn()} />);
    const rows = screen.getAllByRole("button");
    expect(rows[0]).toHaveTextContent("How long is the return window?");
    expect(rows[0]).not.toHaveTextContent("trace-1");
    expect(rows[1]).toHaveTextContent("trace-2, turn 0");
  });

  it("says so when the queue is empty", () => {
    render(<CaseList items={[]} selectedId={null} onSelect={vi.fn()} />);
    expect(screen.getByText(/no pending cases/i)).toBeInTheDocument();
  });

  it("selects a case", async () => {
    const onSelect = vi.fn();
    render(<CaseList items={[item(7)]} selectedId={null} onSelect={onSelect} />);
    await userEvent.setup().click(screen.getByRole("button", { name: /#7/ }));
    expect(onSelect).toHaveBeenCalledWith(7);
  });

  it("marks the selected case", () => {
    render(<CaseList items={[item(1), item(2)]} selectedId={2} onSelect={vi.fn()} />);
    expect(screen.getByRole("button", { name: /#2/ })).toHaveAttribute("aria-current", "true");
  });
});
