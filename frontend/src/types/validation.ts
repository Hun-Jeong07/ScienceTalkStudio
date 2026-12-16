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
  automatic_char_vote?: Vote | null;
  automatic_word_vote?: Vote | null;
  agreement_detail?: {
    level: "FULL" | "PARTIAL" | "NONE" | string;
    exact_text: boolean;
    exact_support: number;
    common_word_count: number;
    word_overlap_ratio: number;
    common_words?: string[];
    punctuation_difference: boolean;
    independent_asr_providers: string[];
    clova_role?: string | null;
  };
  automatic_asr_agreement?: {
    status: "FULL" | "PARTIAL" | "DISAGREEMENT" | "UNALIGNED" | "INSUFFICIENT_EVIDENCE" | string;
    exact_text: boolean;
    common_word_count: number;
    word_overlap_ratio: number;
    independent_asr: boolean;
  };
  comparable: boolean;
  auto_pass: boolean;
  priority_score?: number;
  priority?: "high" | "normal" | "low";
  priority_reasons?: string[];
  priority_reason_labels?: string[];
  review_dimensions?: {
    transcript: "AGREED" | "MISSING" | "DISPUTED" | "UNCERTAIN" | string;
    speaker: "UNCERTAIN" | "CANDIDATE" | string;
    boundary: "MISSING" | "SPLIT_REQUIRED" | "ESTIMATED" | "OBSERVED" | string;
    researcher: "UNCONFIRMED" | "CONFIRMED" | "MODIFIED" | string;
  };
  provider_statuses?: Record<string, {
    status: "AVAILABLE" | "PROVIDER_NOT_RUN" | "PROVIDER_FAILED" | "ALIGNMENT_UNCERTAIN" | "ADJACENT_INCLUDED" | "POSSIBLE_OMISSION" | "NOT_ANALYZED" | string;
    reason: string;
  }>;
  alignment_confidence?: "HIGH" | "MEDIUM" | "LOW";
  agreement_evidence?: {
    exact_text_support: number;
    represented_providers: number;
    successful_providers: number;
    majority_is_not_ground_truth: true;
  };
}
export interface BoundaryCandidate {
  id: string;
  start_ms: number;
  end_ms: number | null;
  end_observed: boolean;
  end_source: "observed" | "next_observed_start" | "coarse_segment_end" | "recording_duration";
  boundary_source: "provider_timestamps" | "clova_start_only" | "vad_candidate";
  boundary_confidence: "HIGH" | "MEDIUM" | "LOW";
  split_required: boolean;
  text_status: "EXACT_SOURCE_TEXT" | "TEXT_SPLIT_REQUIRED";
  source_segment_ids: string[];
  provider_mappings: Record<string, string[]>;
  relations: Record<string, "1_TO_1" | "1_TO_N" | "N_TO_1">;
  speaker_status: "CANDIDATE" | "UNCERTAIN" | "UNASSIGNED";
  speaker_candidates: { speaker_id: string; evidence: { provider: string; label?: string | null; segment_id: string }[] }[];
}
export interface ComparisonReport {
  mode: "mock" | "live";
  run_id: string;
  source_sha256: string;
  result_hashes: Record<string, string>;
  successful_providers: string[];
  provider_roles?: Record<string, string>;
  normalization_policy?: string;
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
    priority_counts?: Record<string, number>;
    high_priority?: number;
    normal_priority?: number;
    low_priority?: number;
    automatic_asr_consensus?: {
      providers: string[];
      comparable_units: number;
      full_match_units: number;
      partial_match_units: number;
      disagreement_units: number;
      uncertain_units: number;
      rate: number | null;
      basis: string;
    };
  };
  not_run: string[];
  boundary_reconstruction?: {
    algorithm: string;
    candidates: BoundaryCandidate[];
    observations: {
      provider: string;
      segment_id: string;
      start_ms: number;
      end_ms: number | null;
      timestamp_source: string;
      kind: "precise" | "start_only";
    }[];
    truncated: boolean;
    limitations: string[];
  };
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
