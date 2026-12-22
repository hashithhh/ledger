// Shapes returned by the promotion API (src/ledger/api/regressions.py).

export interface CaseSummary {
  id: number;
  scorer: string;
  state: string;
  score_value: number;
  threshold: number;
  trace_id: string;
  turn_index: number;
  duplicates: number;
  expected_behaviour_draft: string;
  created_at: string;
  expected_behaviour?: string | null;
  decided_by?: string | null;
  /** ADR-013b: a reviewer supplied the question to replay (metadata-only case). The text is not returned. */
  has_replay_input?: boolean;
}

export interface ToolCall {
  name: string;
  arguments?: Record<string, unknown>;
  result?: unknown;
  error?: string | boolean | null;
}

export interface SnapshotScore {
  scorer: string;
  scorer_version: string;
  value: number;
  rationale: string;
  low_confidence: boolean;
  details: Record<string, unknown>;
}

export interface Snapshot {
  trace_id: string;
  turn_index: number;
  content_stored: boolean;
  /** ADR-025: the content was stored and has since been erased, by the project's policy or on request. */
  content_erased?: boolean;
  input?: string | null;
  output?: string | null;
  retrieved_context?: string[];
  tool_calls?: ToolCall[] | null;
  tool_calls_meta?: ToolCall[];
  model?: string | null;
  score: SnapshotScore;
}

export interface CaseDetail extends CaseSummary {
  snapshot: Snapshot;
  duplicate_ids: number[];
}
