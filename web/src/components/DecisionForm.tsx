import { useState } from "react";

interface Props {
  draft: string;
  busy: boolean;
  onPromote: (expectedBehaviour: string, reason: string) => void;
  onDiscard: (reason: string) => void;
}

// ADR-005: promotion needs a reviewer-confirmed expected behaviour, pre-filled from the judge's rationale.
export function DecisionForm({ draft, busy, onPromote, onDiscard }: Props) {
  const [expected, setExpected] = useState(draft);
  const [reason, setReason] = useState("");
  const hasReason = reason.trim() !== "";
  const canPromote = !busy && hasReason && expected.trim() !== "";

  return (
    <form className="decision" onSubmit={(e) => e.preventDefault()}>
      <label htmlFor="expected">Expected behaviour (required to promote)</label>
      <textarea id="expected" rows={4} value={expected} onChange={(e) => setExpected(e.target.value)} />
      <p className="hint">
        Pre-filled from the judge&apos;s failure rationale. Confirm it or rewrite it as the rubric.
      </p>

      <label htmlFor="reason">Reason (recorded in the audit log)</label>
      <input id="reason" type="text" value={reason} onChange={(e) => setReason(e.target.value)} />

      <div className="actions">
        <button type="button" disabled={!canPromote} onClick={() => onPromote(expected.trim(), reason.trim())}>
          Promote to regression suite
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
