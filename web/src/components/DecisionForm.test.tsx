import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DecisionForm } from "./DecisionForm";

function setup(draft = "FAKE: answer with the refund window") {
  const onPromote = vi.fn();
  const onDiscard = vi.fn();
  render(<DecisionForm draft={draft} busy={false} onPromote={onPromote} onDiscard={onDiscard} />);
  return { onPromote, onDiscard, user: userEvent.setup() };
}

describe("DecisionForm", () => {
  it("pre-fills the expected behaviour with the judge's draft (ADR-005)", () => {
    setup();
    expect(screen.getByLabelText(/expected behaviour/i)).toHaveValue("FAKE: answer with the refund window");
  });

  it("keeps promote and discard disabled until a reason is given", async () => {
    const { user } = setup();
    expect(screen.getByRole("button", { name: /approve as a test/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /discard/i })).toBeDisabled();
    await user.type(screen.getByLabelText(/reason/i), "FAKE: real regression");
    expect(screen.getByRole("button", { name: /approve as a test/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /discard/i })).toBeEnabled();
  });

  it("rejects a blank expected behaviour for promotion but still allows discard", async () => {
    const { user } = setup();
    await user.clear(screen.getByLabelText(/expected behaviour/i));
    await user.type(screen.getByLabelText(/expected behaviour/i), "   ");
    await user.type(screen.getByLabelText(/reason/i), "FAKE reason");
    expect(screen.getByRole("button", { name: /approve as a test/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /discard/i })).toBeEnabled();
  });

  it("sends trimmed values", async () => {
    const { user, onPromote, onDiscard } = setup();
    await user.clear(screen.getByLabelText(/expected behaviour/i));
    await user.type(screen.getByLabelText(/expected behaviour/i), "  FAKE: one search, then answer  ");
    await user.type(screen.getByLabelText(/reason/i), "  FAKE: loops  ");
    await user.click(screen.getByRole("button", { name: /approve as a test/i }));
    expect(onPromote).toHaveBeenCalledWith("FAKE: one search, then answer", "FAKE: loops");
    await user.click(screen.getByRole("button", { name: /discard/i }));
    expect(onDiscard).toHaveBeenCalledWith("FAKE: loops");
  });

  it("disables both buttons while a decision is in flight", () => {
    render(<DecisionForm draft="x" busy={true} onPromote={vi.fn()} onDiscard={vi.fn()} />);
    expect(screen.getByRole("button", { name: /approve as a test/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /discard/i })).toBeDisabled();
  });
});
