import type {
  DeletionRequest,
  RetentionPolicy,
  RetentionPreview,
  RetentionState,
} from "../types/retention";
import { retentionCategories } from "../types/retention";
export const retentionPolicy: RetentionPolicy = {
  revision: 0,
  policy: {
    days: {
      original_audio: null,
      temporary_audio: null,
      asr_original: null,
      reviewed_transcript: null,
      edit_history: null,
    },
    authority: "",
    automatic_execution: false,
  },
  updated_at: null,
  execution_available: false,
};
export const deletionRequest: DeletionRequest = {
  approval_scope: "metadata_review_only",
  id: "request",
  project_id: "p",
  job_id: "j",
  requester_uid: "owner",
  categories: ["original_audio"],
  reason: "research_complete",
  reference: "CASE-TEST",
  status: "REQUESTED",
  revision: 1,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  execution_available: false,
};
export const retentionState: RetentionState = {
  project_id: "p",
  job_id: "j",
  policy: retentionPolicy,
  hold: { revision: 0, active: false },
  items: [],
  next_cursor: null,
  execution_available: false,
};
export const retentionPreview: RetentionPreview = {
  project_id: "p",
  job_id: "j",
  request_id: null,
  request_revision: null,
  categories: ["original_audio"],
  preview_token: "opaque-preview-token",
  complete: true,
  active_work: false,
  hold: { revision: 0, active: false },
  policy_revision: 0,
  job_revision: 1,
  fingerprint: "manifest",
  execution_available: false,
  external_provider_copies: "unknown",
  scope: "this_server_and_project_metadata",
  editor_depends_on_asr_original: true,
  observed_at: "2026-12-01T00:00:00Z",
  artifacts: Object.fromEntries(
    retentionCategories.map((kind) => [
      kind,
      {
        local_files: kind === "original_audio" ? 1 : 0,
        local_bytes: kind === "original_audio" ? 44 : 0,
        metadata_records: 0,
        retention_days: null,
        anchor_at: null,
        due_at: null,
        due: null,
      },
    ]),
  ) as RetentionPreview["artifacts"],
};
