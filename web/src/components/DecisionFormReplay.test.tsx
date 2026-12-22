import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DecisionForm } from "./DecisionForm";

// ADR-013b option B: a case from a metadata-only project needs a reviewer-supplied question to replay.
describe("DecisionForm replay input", () => {
  it("does not show the replay field for a content-stored case", () => {
    render(<DecisionForm draft="FAKE" busy={false} onPromote={vi.fn()} onDiscard={vi.fn()} />);
    expect(screen.queryByLabelText(/question to replay/i)).toBeNull();
  });

  it("requires the replay input before promoting a metadata-only case, and sends it verbatim", async () => {
    const onPromote = vi.fn();
    const user = userEvent.setup();
    render(<DecisionForm draft="FAKE: one search" busy={false} needsReplayInput onPromote={onPromote} onDiscard={vi.fn()} />);
    await user.type(screen.getByLabelText(/reason/i), "FAKE: loops");
    expect(screen.getByRole("button", { name: /approve as a test/i })).toBeDisabled();
    await user.type(screen.getByLabelText(/question to replay/i), "  FAKE: refund window?");
    expect(screen.getByRole("button", { name: /approve as a test/i })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: /approve as a test/i }));
    expect(onPromote).toHaveBeenCalledWith("FAKE: one search", "FAKE: loops", "  FAKE: refund window?");
  });

  it("still allows discarding a metadata-only case without a replay input", async () => {
    const onDiscard = vi.fn();
    const user = userEvent.setup();
    render(<DecisionForm draft="FAKE" busy={false} needsReplayInput onPromote={vi.fn()} onDiscard={onDiscard} />);
    await user.type(screen.getByLabelText(/reason/i), "FAKE: not a bug");
    await user.click(screen.getByRole("button", { name: /discard/i }));
    expect(onDiscard).toHaveBeenCalledWith("FAKE: not a bug");
  });
});
