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
  /** The question, when the project stores content and it has not been erased. */
  input?: string | null;
  expected_behaviour_draft: string;
  created_at: string;
  expected_behaviour?: string | null;
  decided_by?: string | null;
  decided_at?: string | null;
  decision_reason?: string | null;
  scorer_version?: string;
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

export interface Stats {
  project: string;
  key: { label: string; role: string };
  cases: { pending: number; promoted: number; discarded: number };
}

export interface RunSummary {
  id: number;
  state: "passed" | "regressed" | "error" | "running";
  label: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface RunCase {
  case_id: number;
  input: string | null;
  expected_behaviour: string | null;
  threshold: number;
  verdict: "pass" | "fail" | "error" | "pending";
  reason?: string;
  attempts: {
    attempt: number;
    passed: boolean | null;
    value: number | null;
    rationale: string | null;
    status: string;
    agent_error: string | null;
  }[];
}

export interface Run extends RunSummary {
  summary: { passed: number; failed: number; error: number; pending: number };
  cases: RunCase[];
  min_passes: number;
  k: number;
}
