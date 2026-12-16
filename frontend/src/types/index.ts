import type { ManualAddition } from "../services/manual-addition";

export interface Project {
  id: string;
  title: string;
  description: string;
  created_at: string;
  owner_uid: string;
  updated_at: string;
  collaborator_uids: string[];
  revision: number;
  archived: boolean;
}
export type AuthMode = "mock" | "emulator" | "firebase";
export interface AppUser {
  uid: string;
  display_name: string;
  email: string;
  role: "pending" | "researcher" | "collaborator" | "admin";
  approved: boolean;
  mode: AuthMode;
}
export interface Member {
  uid: string;
  display_name: string;
  email: string;
}
export interface Segment {
  id: string;
  start_ms: number | null;
  end_ms: number | null;
  timestamp_source?: string;
  original_start_ms?: number | null;
  original_end_ms?: number | null;
  original_timestamp_source?: string;
  speaker: string;
  speaker_id?: string | null;
  text: string;
  original_text: string;
  candidates: { provider: string; text: string }[];
  agreement: "AGREED" | "PARTIAL_AGREEMENT" | "DISAGREEMENT" | "SINGLE_PROVIDER" | "HUMAN_ADDED";
  manually_added?: boolean;
  status: "NEEDS_REVIEW" | "REVIEWED" | "UNRESOLVED";
  revision: number;
  reviewed_by: string | null;
  reasons: string[];
  alignment_confidence?: "HIGH" | "MEDIUM" | "LOW";
  agreement_evidence?: {
    exact_text_support: number;
    represented_providers: number;
    successful_providers: number;
    majority_is_not_ground_truth: boolean;
  };
  priority_score?: number;
  priority?: "high" | "normal" | "low";
  priority_reasons?: string[];
  priority_reason_labels?: string[];
  review_dimensions?: {
    transcript: string;
    speaker: string;
    boundary: string;
    researcher: string;
  };
  source_segment_ids?: string[];
  parent_ids?: string[];
  order_key?: number[];
}
export interface Transcript {
  id: string;
  title: string;
  mode: "mock" | "live";
  project_id?: string;
  job_id?: string;
  run_id?: string;
  writable?: boolean;
  structure_revision?: number;
  all_segment_revisions?: Record<string, number>;
  structure_undo?: StructureUndo | null;
  structure_redo?: StructureRedo | null;
  audio?: OriginalAudioInfo;
  source?: {
    provider: string;
    model: string;
    source_sha256: string;
    result_sha256: string;
    evidence_sha256?: string;
    result_hashes?: Record<string, string>;
  };
  segments: Segment[];
  edits: unknown[];
  speaker_identity_event_id?: string;
  speaker_identity_replay_of?: string;
  clova_alignment?: ClovaAlignment;
  quality?: QualityReport;
}
export interface ClovaAlignment {
  status: "AVAILABLE" | "NOT_AVAILABLE";
  sentences: Array<{ id: string; source_row_id: string; speaker_id?: string | null; speaker_label?: string | null; text: string; source_start_ms: number | null; end_ms: number | null; split_confidence?: string }>;
  common_time_axis: Array<{ id: string; start_ms: number; end_ms: number; alignment_confidence?: string; texts?: Record<string, string> }>;
  matches: Array<{ sentence_id: string; status: string; axis_ids: string[]; relation?: string; evidence?: string[] }>;
  unlinked_sentence_ids?: string[];
  manual?: { revision: number; links: Record<string, string[]>; unlinked_sentence_ids: string[]; event_id?: string | null };
}
export interface QualityReport {
  checked_at: string;
  finalized: boolean;
  can_export: boolean;
  categories: { integrity_errors: Array<Record<string, unknown>>; researcher_review_recommended: Array<Record<string, unknown>>; informational: Array<Record<string, unknown>> };
  counts: { integrity_errors: number; review_recommended: number; informational: number };
}
export interface OriginalAudioInfo {
  format: string;
  duration_seconds: number;
  size_bytes: number;
  codec?: string;
  sample_rate?: number;
  channels?: number;
  stream_bitrate_bps?: number | null;
  container_bitrate_bps?: number | null;
  participant_count?: number | null;
}
export interface AudioWaveform {
  version: number;
  source_sha256: string;
  duration_seconds: number;
  peaks: number[];
}
export interface ReviewContext {
  project_id: string;
  job_id: string;
  run_id: string;
}
export type AudioContext = Pick<ReviewContext, "project_id" | "job_id"> & {
  run_id?: string;
};
export interface ReviewEvent {
  id: string;
  segment_id: string;
  editor_name: string;
  editor_uid: string;
  created_at: string;
  before: Segment | null;
  after: Segment | null;
  operation?:
    | "SPLIT"
    | "MERGE"
    | "INSERT"
    | "DELETE"
    | "RESTORE"
    | "DEDUPLICATE"
    | "RESTORE_DUPLICATE"
    | "UNDO"
    | "REDO";
  undo_of_event_id?: string;
  undo_of_operation?:
    | "SPLIT"
    | "MERGE"
    | "INSERT"
    | "DELETE"
    | "RESTORE"
    | "DEDUPLICATE"
    | "RESTORE_DUPLICATE";
  redo_of_event_id?: string;
  redo_of_operation?:
    | "SPLIT"
    | "MERGE"
    | "INSERT"
    | "DELETE"
    | "RESTORE"
    | "DEDUPLICATE"
    | "RESTORE_DUPLICATE";
  before_segments?: Segment[];
  after_segments?: Segment[];
  after_structure_revision?: number;
}
export type StructureAction =
  | { kind: "split"; text_offset: number; split_ms: number | null }
  | { kind: "merge"; separator: "" | " " | "\n"; speaker: string }
  | { kind: "undo" | "redo"; event_id: string }
  | { kind: "insert"; data: ManualAddition }
  | { kind: "delete" }
  | { kind: "restore"; data: SelectedRestore }
  | { kind: "restore_batch"; data: BatchRestore }
  | { kind: "deduplicate"; data: DuplicateDecision }
  | { kind: "restore_duplicate"; data: DuplicateRestoration };
export interface StructureUndo {
  event_id: string | null;
  operation:
    | "SPLIT"
    | "MERGE"
    | "INSERT"
    | "DELETE"
    | "RESTORE"
    | "DEDUPLICATE"
    | "RESTORE_DUPLICATE"
    | null;
  can_undo: boolean;
  blocked_reason: string;
  current_segments: Pick<
    Segment,
    "id" | "text" | "speaker" | "start_ms" | "end_ms" | "status" | "revision"
  >[];
  restored_segments: Pick<
    Segment,
    "id" | "text" | "speaker" | "start_ms" | "end_ms" | "status" | "revision"
  >[];
}
export type StructureRedo = Omit<StructureUndo, "can_undo"> & {
  can_redo: boolean;
};
export interface StructureResult {
  transcript: Transcript;
  selected_segment_id: string;
  operation_id: string;
}
export interface System {
  mode: "mock" | "cloudflare" | "multi";
  auth_mode: AuthMode;
  external_calls_enabled: boolean;
  monthly_budget_krw: number;
  services: { name: string; status: string }[];
}
export type SegmentDraft = Pick<
  Segment,
  "revision" | "text" | "speaker" | "status"
> & { timing?: { start_ms: number | null; end_ms: number | null } };

export interface AudioJob {
  id: string;
  project_id: string;
  owner_uid: string;
  file_name: string;
  size_bytes: number;
  sha256: string;
  participant_count?: number | null;
  status:
    | "UPLOADING"
    | "VALIDATING"
    | "READY"
    | "FAILED"
    | "CANCELLED"
    | "EXPIRED";
  archived: boolean;
  uploaded_bytes: number;
  storage?: "server_private_disk" | "gcs_private";
  storage_object?: string | null;
  revision: number;
  created_at: string;
  expires_at: string;
  chunk_bytes: number;
  error: string | null;
  audio: {
    format: string;
    codec: string;
    duration_seconds: number;
    sample_rate: number;
    channels: number;
    stream_bitrate_bps?: number | null;
    container_bitrate_bps?: number | null;
  } | null;
}

export type ProviderKey = "cloudflare" | "google" | "openrouter" | "clova";
export type RunScenario =
  | "success"
  | "disagreement"
  | "partial_failure"
  | "failure"
  | "timeout";
export interface RunProviderState {
  status:
    | "PENDING"
    | "RUNNING"
    | "SUCCEEDED"
    | "FAILED"
    | "UNKNOWN"
    | "CANCELLED"
    | "SKIPPED";
  inherited: boolean;
  attempts: number;
  error_code: string | null;
  result_run_id: string | null;
  result_sha256: string | null;
  completed_chunks?: number;
  total_chunks?: number;
}
export interface TranscriptionRun {
  segmentation_plan?: ASRPlan | null;
  id: string;
  project_id: string;
  job_id: string;
  scenario: RunScenario | null;
  status:
    | "QUEUED"
    | "RUNNING"
    | "SUCCEEDED"
    | "PARTIAL"
    | "FAILED"
    | "CANCELLED";
  mode: "mock" | "live";
  audio_processed: boolean;
  external_asr_calls: number;
  provider_charge_krw: number | null;
  cancel_requested: boolean;
  created_at: string;
  providers: Record<Exclude<ProviderKey, "clova">, RunProviderState> &
    Partial<Record<"clova", RunProviderState>>;
}
export interface ProviderResult {
  overlap_review?: {
    automatically_removed: false;
    candidates: {
      left_segment_id: string;
      right_segment_id: string;
      start_ms: number;
      end_ms: number;
      reason: string;
    }[];
  };
  mode: "mock" | "live";
  audio_processed: boolean;
  raw: unknown;
  transcript: {
    provider: string;
    model: string;
    mode: string;
    text: string;
    segments: {
      id: string;
      text: string;
      start_ms: number | null;
      end_ms: number | null;
      timestamp_source: string;
    }[];
  };
}

export interface ClovaImportPreview {
  adapter_version: string;
  workbook_sha256: string;
  source_audio_sha256: string;
  sheets: {
    name: string;
    utterance_count: number;
    speaker_count: number;
    first_start_ms: number;
    last_start_ms: number;
    within_audio_duration: boolean;
  }[];
}

export interface SelectedRestore {
  structure_revision: number;
  segment_revisions: Record<string, number>;
  segment_id: string;
  revision: number;
  deletion_event_id: string;
}
export interface DeletedUtterances {
  structure_revision: number;
  segment_revisions: Record<string, number>;
  source_sha256: string;
  result_sha256: string;
  items: {
    segment: Segment;
    deletion_event_id: string;
    deleted_at: string;
    deleted_by: string;
    can_restore: boolean;
    blocked_reason: string;
  }[];
}

export interface BatchRestore {
  structure_revision: number;
  segment_revisions: Record<string, number>;
  items: Pick<
    SelectedRestore,
    "segment_id" | "revision" | "deletion_event_id"
  >[];
}

export interface ASRPlan {
  version: 1;
  strategy: "fixed30" | "webrtc_boundary";
  source_sha256: string;
  sha256: string;
  duration_ms: number;
  max_chunk_ms: number;
  overlap_ms: number;
  vad_mode?: number;
  forced_boundary_count?: number;
  chunks: { index: number; start_ms: number; end_ms: number }[];
}
export interface ASRSelection {
  segmentation_strategy: "webrtc_boundary";
  vad_mode: number;
  plan_sha256: string;
}

export interface DuplicateDecision {
  structure_revision: number;
  result_sha256: string;
  candidate_id: string;
  remove_from: "left" | "right";
  left_revision: number;
  right_revision: number;
}
export interface DuplicateRestoration {
  structure_revision: number;
  result_sha256: string;
  segment_id: string;
  revision: number;
  exclusion_event_id: string;
  segment_revisions: Record<string, number>;
}
type DuplicateSegment = Pick<
  Segment,
  "id" | "text" | "speaker" | "start_ms" | "end_ms" | "revision"
>;
export interface DuplicateReport {
  scan?: {
    limited: boolean;
    limited_reasons: string[];
    comparisons: number;
    characters_scanned: number;
    comparison_limit: number;
    character_budget: number;
  };
  algorithm_version: 2;
  source_sha256: string;
  result_sha256: string;
  structure_revision: number;
  segment_revisions: Record<string, number>;
  automatically_removed: false;
  candidate_limit: number;
  boundary_segment_limit: number;
  maximum_segment_characters: number;
  candidate_limit_reached: boolean;
  items: {
    candidate_id: string;
    matched_text: string;
    reason: "exact_text_at_overlap" | "verbatim_suffix_prefix";
    start_ms: number;
    end_ms: number;
    left: DuplicateSegment;
    right: DuplicateSegment;
    left_after_text: string;
    right_after_text: string;
    can_resolve: boolean;
    blocked_reason: string;
  }[];
  excluded: {
    segment: Segment;
    replacement_segments: Segment[];
    exclusion_event_id: string;
    excluded_at: string;
    excluded_by: string;
    can_restore: boolean;
    blocked_reason: string;
  }[];
}
