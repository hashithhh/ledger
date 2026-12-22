import { Scorer } from "./Scorer";
import type { CaseSummary } from "../types";

interface Props {
  items: CaseSummary[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}

export function CaseList({ items, selectedId, onSelect }: Props) {
  return (
    <nav aria-label="Pending cases" className="case-list">
      {items.length === 0 ? (
        <p className="empty">No pending cases. Refresh after new failures arrive.</p>
      ) : (
        <ul>
          {items.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                aria-current={c.id === selectedId ? "true" : undefined}
                onClick={() => onSelect(c.id)}
              >
                <span className="case-id">#{c.id}</span> <span className="scorer"><Scorer id={c.scorer} /></span>{" "}
                <span className="score">
                  {c.score_value} &lt; {c.threshold}
                </span>
                <span className="where">
                  {c.trace_id}, turn {c.turn_index}
                </span>
                {c.duplicates > 0 && <span className="badge">+{c.duplicates} duplicates</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}
