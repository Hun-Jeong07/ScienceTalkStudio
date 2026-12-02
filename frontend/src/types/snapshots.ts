import type { ReviewEvent, Transcript } from "./index";
export interface SnapshotInput {
  request_id: string;
  label: string;
  result_sha256: string;
  structure_revision: number;
  segment_revisions: Record<string, number>;
}
export interface SnapshotRow {
  id: string;
  project_id: string;
  job_id: string;
  run_id: string;
  label: string;
  state: "PREPARING" | "READY" | "CANCELLED";
  revision: number;
  captured_at: string;
  segment_count: number;
  history_count: number;
  transcript_sha256: string;
  history_sha256: string;
  read_only: true;
  contains_normalized_asr_references: true;
  can_resume: boolean;
}
export interface SnapshotPage {
  items: SnapshotRow[];
  can_create: boolean;
  next_cursor: string | null;
}
export interface SnapshotView {
  manifest: SnapshotRow;
  transcript: Transcript & {
    snapshot: { id: string; captured_at: string; read_only: true };
    export_scope: "immutable_reviewed_snapshot";
  };
}
export interface SnapshotHistory {
  snapshot_id: string;
  total: number;
  items: ReviewEvent[];
  next_offset: number | null;
}
