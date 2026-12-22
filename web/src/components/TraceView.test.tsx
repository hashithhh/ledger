import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Snapshot } from "../types";
import { TraceView } from "./TraceView";

const score = {
  scorer: "task_completion",
  scorer_version: "v",
  value: 0.1,
  rationale: "FAKE: did not answer",
  low_confidence: true,
  details: {},
};

describe("TraceView", () => {
  it("shows question, context, tool calls, answer and the failing score", () => {
    const snap: Snapshot = {
      trace_id: "trace-7",
      turn_index: 2,
      content_stored: true,
      input: "FAKE: where is A-1?",
      output: "FAKE: not sure",
      retrieved_context: ["FAKE: A-1 shipped"],
      model: "fake-model",
      tool_calls: [{ name: "lookup", arguments: { order_id: "A-1" }, error: "Timeout" }],
      score,
    };
    render(<TraceView snapshot={snap} />);
    expect(screen.getByText("FAKE: where is A-1?")).toBeInTheDocument();
    expect(screen.getByText("FAKE: not sure")).toBeInTheDocument();
    expect(screen.getByText("FAKE: A-1 shipped")).toBeInTheDocument();
    expect(screen.getByText("lookup")).toBeInTheDocument();
    expect(screen.getByText(/"order_id": "A-1"/)).toBeInTheDocument();
    expect(screen.getByText(/Timeout/)).toBeInTheDocument();
    expect(screen.getByText("FAKE: did not answer")).toBeInTheDocument();
    expect(screen.getByText(/low confidence/i)).toBeInTheDocument();
    expect(screen.getByText(/trace-7/)).toBeInTheDocument();
  });

  it("renders content as text, never as HTML", () => {
    const snap: Snapshot = {
      trace_id: "t",
      turn_index: 0,
      content_stored: true,
      input: "<img src=x onerror=alert(1)>",
      output: "<b>bold</b>",
      retrieved_context: [],
      tool_calls: [],
      score,
    };
    const { container } = render(<TraceView snapshot={snap} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(screen.getByText("<b>bold</b>")).toBeInTheDocument();
  });

  it("explains metadata-only cases instead of showing content (ADR-013)", () => {
    const snap: Snapshot = {
      trace_id: "t",
      turn_index: 0,
      content_stored: false,
      tool_calls_meta: [{ name: "lookup", error: true }],
      score,
    };
    render(<TraceView snapshot={snap} />);
    expect(screen.getByText(/stores metadata only/i)).toBeInTheDocument();
    expect(screen.getByText("lookup")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /question/i })).toBeNull();
  });
  it("says that erased content was erased, not that it was never stored (ADR-025)", () => {
    const snap: Snapshot = {
      trace_id: "t",
      turn_index: 0,
      content_stored: false,
      content_erased: true,
      tool_calls_meta: [{ name: "lookup", error: true }],
      score,
    };
    render(<TraceView snapshot={snap} />);
    expect(screen.getByText(/were erased/i)).toBeInTheDocument();
    expect(screen.getByText("lookup")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /question/i })).toBeNull();
  });
});
