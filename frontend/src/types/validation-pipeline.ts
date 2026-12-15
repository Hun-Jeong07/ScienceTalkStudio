import type { ReviewContext } from "./index";
export type ValidationStage =
  | "agreement"
  | "speech"
  | "terms"
  | "speaker"
  | "additional"
  | "human";
export type EightStage =
  | "preprocess"
  | "providers"
  | "alignment"
  | ValidationStage;
export type StageStatus = "PASS" | "HOLD" | "NOT_ANALYZED" | "NOT_REQUESTED";
export interface StageEvidence {
  status: StageStatus;
  reasons: string[];
  method?: string;
  neighbor_ids?: string[];
  pairs?: { providers: string[]; word_edit_distance: number }[];
  independent_evidence_added?: false;
}
export interface PipelineOptions {
  glossary: string[];
  perform_vad: boolean;
  vad_mode: number;
  parent_report_id?: string | null;
  selected_units?: string[];
}
export interface PipelineUnit {
  id: string;
  kind: "asr" | "vad_gap" | "saved_only";
  start_ms: number | null;
  end_ms: number | null;
  candidates: { provider: string; text: string; segment_ids: string[] }[];
  review_ids: string[];
  terms: string[];
  flags: string[];
  stages: Record<ValidationStage, StageEvidence>;
  /** Added in schema v2; legacy reports only have `stages`. */
  pipeline_stages?: Record<EightStage, StageEvidence>;
  automatic_candidate: boolean;
  human_confirmed: boolean;
  needs_review: boolean;
  priority: "high" | "normal" | "low";
  priority_score: number;
  priority_reasons?: string[];
  priority_reason_labels?: string[];
  review_dimensions?: {
    transcript: string;
    speaker: string;
    boundary: string;
    researcher: string;
  };
}
export interface PipelineResult {
  schema_version: number;
  algorithm: string;
  source_fingerprint: string;
  mode: "live" | "mock";
  capture: {
    source_sha256: string;
    result_hashes: Record<string, string>;
    run_revision: number;
    options: PipelineOptions;
    catalog: {
      revision: number;
      version_id: string | null;
      source: { title: string } | null;
      term_count: number;
    };
    review: {
      structure_revision: number;
      segment_revisions: Record<string, number>;
      content_sha256: string;
    } | null;
  };
  vad: {
    sha256: string;
    engine: { name: string; version: string };
    interval_count: number;
    classified_voiced_ms: number;
  } | null;
  vad_reason: string | null;
  units: PipelineUnit[];
  parent_report_id: string | null;
  selected_units: string[];
  external_asr_calls: 0;
  official_curriculum_verified: false;
  automatic_is_human_confirmation: false;
  summary: {
    total_units: number;
    automatic_candidates: number;
    human_confirmed: number;
    needs_review: number;
    high_priority: number;
    normal_priority?: number;
    low_priority?: number;
    human_confirmation_rate: number | null;
    stages: Record<
      ValidationStage,
      Record<StageStatus, number> & {
        denominator: number;
        pass_rate: number | null;
      }
    >;
    eight_stages?: Record<
      EightStage,
      Record<StageStatus, number> & { denominator: number; pass_rate: number | null }
    >;
    cumulative: {
      through: ValidationStage;
      passed: number;
      eligible: number;
      total: number;
      rate: number | null;
      eligible_rate: number | null;
    }[];
  };
}
export interface PipelinePreview {
  result: PipelineResult;
  result_sha256: string;
  writable: boolean;
}
export interface PipelineSave extends PipelineOptions {
  request_id: string;
  label: string;
  source_fingerprint: string;
  expected_result_sha256: string;
}
export interface PipelineReport extends ReviewContext {
  id: string;
  label: string;
  created_at: string;
  read_only: true;
  report_sha256: string;
  result_sha256: string;
  result: PipelineResult;
  input: Omit<PipelineSave, "request_id">;
}
export interface PipelinePage {
  items: Pick<
    PipelineReport,
    "id" | "label" | "created_at" | "report_sha256"
  >[];
  next_cursor: string | null;
}
