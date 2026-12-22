import { useState } from "react";

interface Props {
  draft: string;
  busy: boolean;
  /** ADR-013b: the case comes from a metadata-only project, so the reviewer must supply the question to replay. */
  needsReplayInput?: boolean;
  onPromote: (expectedBehaviour: string, reason: string, replayInput?: string) => void;
  onDiscard: (reason: string) => void;
}

// ADR-005: promotion needs a reviewer-confirmed expected behaviour, pre-filled from the judge's rationale.
export function DecisionForm({ draft, busy, needsReplayInput = false, onPromote, onDiscard }: Props) {
  const [expected, setExpected] = useState(draft);
  const [reason, setReason] = useState("");
  const [replayInput, setReplayInput] = useState("");
  const hasReason = reason.trim() !== "";
  const hasReplayInput = !needsReplayInput || replayInput.trim() !== "";
  const canPromote = !busy && hasReason && expected.trim() !== "" && hasReplayInput;

  function promote() {
    // The replay input is sent verbatim (it is the question the gate will replay), only when required.
    if (needsReplayInput) onPromote(expected.trim(), reason.trim(), replayInput);
    else onPromote(expected.trim(), reason.trim());
  }

  return (
    <form className="decision" onSubmit={(e) => e.preventDefault()}>
      <label htmlFor="expected">Expected behaviour (required for approval)</label>
      <textarea maxLength={4000} id="expected" rows={4} value={expected} onChange={(e) => setExpected(e.target.value)} />
      <p className="hint">
        Use the draft above to describe what the agent should do.
      </p>

      {needsReplayInput && (
        <>
          <label htmlFor="replay-input">Question to replay (required: this project stores no content)</label>
          <textarea
            maxLength={10000} id="replay-input"
            rows={3}
            value={replayInput}
            onChange={(e) => setReplayInput(e.target.value)}
          />
          <p className="hint">
            The gate re-runs the agent on this question. Only a hash of it goes into the audit log; the server
            cannot check that it matches the original turn.
          </p>
        </>
      )}

      <label htmlFor="reason">Reason (required for either decision)</label>
      <input maxLength={2000} id="reason" type="text" value={reason} onChange={(e) => setReason(e.target.value)} />

      <div className="actions">
        <button type="button" disabled={!canPromote} onClick={promote}>
          Approve as a test
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy || !hasReason}
          onClick={() => onDiscard(reason.trim())}
        >
          Discard
        </button>
      </div>
    </form>
  );
}
