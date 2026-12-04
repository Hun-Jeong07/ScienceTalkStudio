import type { StudyCondition } from "./study-timing";
export type Grade = "unscored" | "correct" | "error";
export interface GoldUnit {
  id: string;
  text: string;
  speaker: string;
  negation_check: boolean;
  terms: string[];
  overlap: boolean;
}
export interface UnitScore {
  presence: "unscored" | "present" | "missing";
  reviewed: "unscored" | "yes" | "no";
  negation: Grade;
  terms: Grade[];
  speaker: Grade;
  overlap: Grade;
}
export interface Assessment {
  scores: Record<string, UnitScore>;
  timing_sessions: { id: string; revision: number }[];
  preprocessing_start?: string;
  preprocessing_end?: string;
  time_basis: string;
}
export interface EvaluationInput {
  request_id: string;
  validation_report_id?: string;
  source_fingerprint: string;
  label: string;
  reference_basis: string;
  reference_kind: "researcher_supplied" | "synthetic_example";
  reference_checked: true;
  reference_independent: boolean;
  consent: "authorized_non_student_reference";
  units: GoldUnit[];
  assessments: Partial<Record<StudyCondition, Assessment>>;
}
export interface EvaluationCapture {
  validation_report?: {
    id: string;
    label: string;
    created_at: string;
    report_sha256: string;
    copy_sha256: string;
    algorithm: string;
    experimental_order_verified: false;
    summary: {
      total_units: number;
      human_confirmed: number;
      automatic_candidates: number;
    };
  };
  mode: "mock" | "live";
  source_sha256: string;
  run_revision: number;
  conditions: Record<
    StudyCondition,
    {
      available: boolean;
      reason: string | null;
      text: string | null;
      models: string[];
      multistage_verified?: boolean;
      unresolved_tokens?: number;
    }
  >;
}
export interface EvaluationSources extends EvaluationCapture {
  source_fingerprint: string;
  writable: boolean;
  timing_list_complete: boolean;
  timing_sessions: {
    id: string;
    revision: number;
    condition: StudyCondition;
    active_ms: number;
    finished_at: string;
  }[];
}
export interface HumanMetric {
  numerator: number;
  denominator: number;
  eligible: number;
  unscored: number;
  rate: number | null;
  complete: boolean;
}
export interface EvaluationResult {
  schema_version: number;
  mode: "mock" | "live";
  reference_kind: EvaluationInput["reference_kind"];
  source_fingerprint: string;
  capture: EvaluationCapture;
  engine: { name: string; rapidfuzz: string; normalization: string };
  five_condition_design_complete: false;
  improvement_claim_allowed: false;
  conditions: Record<
    StudyCondition,
    {
      available: boolean;
      reason: string | null;
      metrics: Record<
        "cer" | "wer",
        { errors: number; reference_units: number; rate: number | null }
      > | null;
      human: Record<
        | "omission"
        | "negation"
        | "term"
        | "speaker"
        | "overlap"
        | "human_reviewed",
        HumanMetric
      > | null;
      timing: {
        review_active_ms: number | null;
        preprocessing_elapsed_ms: number | null;
      } | null;
    }
  >;
}
export interface EvaluationReport {
  id: string;
  label: string;
  created_at: string;
  report_sha256: string;
  read_only: true;
  input: EvaluationInput;
  result: EvaluationResult;
}
export interface EvaluationPage {
  items: Pick<
    EvaluationReport,
    "id" | "label" | "created_at" | "report_sha256" | "read_only"
  >[];
  next_cursor: string | null;
}
