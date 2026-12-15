export interface Vote {
  text: string;
  unresolved_count: number;
  disputed: {
    index: number;
    selected: string | null;
    unresolved: boolean;
    alternatives: { token: string | null; votes: number }[];
  }[];
}
export type ComparisonStatus =
  | "AGREED"
  | "PARTIAL_AGREEMENT"
  | "DISAGREEMENT"
  | "MISSING_IN_ONE"
  | "MISSING_IN_MULTIPLE"
  | "UNALIGNED"
  | "INSUFFICIENT_EVIDENCE";
export interface ComparisonUnit {
  id: string;
  start_ms: number | null;
  end_ms: number | null;
  status: ComparisonStatus;
  flags: string[];
  missing_providers: string[];
  candidates: {
    provider: string;
    text: string;
    segments: { id: string; text: string; timestamp_source: string }[];
  }[];
  character_vote: Vote | null;
  word_vote: Vote | null;
  comparable: boolean;
  auto_pass: boolean;
  alignment_confidence?: "HIGH" | "MEDIUM" | "LOW";
  agreement_evidence?: {
    exact_text_support: number;
    represented_providers: number;
    successful_providers: number;
    majority_is_not_ground_truth: true;
  };
}
export interface ComparisonReport {
  mode: "mock" | "live";
  run_id: string;
  source_sha256: string;
  result_hashes: Record<string, string>;
  successful_providers: string[];
  provider_states: Record<string, string>;
  glossary: string[];
  segments: ComparisonUnit[];
  summary: {
    total_units: number;
    comparable_units: number;
    auto_pass_units: number;
    review_units: number;
    auto_pass_rate: number | null;
    comparable_pass_rate: number | null;
    duration_pass_rate: number | null;
    timed_duration_ms: number;
    auto_pass_duration_ms: number;
    status_counts: Record<string, number>;
  };
  not_run: string[];
}
export interface ErrorRate {
  errors: number;
  reference_units: number;
  hypothesis_units: number;
  substitutions: number;
  deletions: number;
  insertions: number;
  rate: number | null;
}
export interface EvaluationResult {
  cer: ErrorRate;
  wer: ErrorRate;
  normalization: string;
}
