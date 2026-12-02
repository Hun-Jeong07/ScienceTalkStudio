export const retentionLabels = {
  original_audio: "원본 음성",
  temporary_audio: "변환 파일·분석 캐시",
  asr_original: "ASR 원본 결과",
  reviewed_transcript: "검토 전사문",
  edit_history: "수정 이력",
} as const;
export type RetentionCategory = keyof typeof retentionLabels;
export const retentionCategories = Object.keys(
  retentionLabels,
) as RetentionCategory[];
export interface RetentionPolicy {
  revision: number;
  policy: {
    days: Record<RetentionCategory, number | null>;
    authority: string;
    automatic_execution: false;
  };
  updated_at: string | null;
  execution_available: false;
}
export interface RetentionHold {
  revision: number;
  active: boolean;
  reason?: string;
  actor_uid?: string;
  created_at?: string;
}
export interface DeletionRequest {
  approval_scope: "metadata_review_only";
  id: string;
  project_id: string;
  job_id: string;
  requester_uid: string;
  categories: RetentionCategory[];
  reason:
    | "research_complete"
    | "mistaken_upload"
    | "consent_withdrawn"
    | "other";
  reference: string;
  status: "REQUESTED" | "APPROVED" | "REJECTED" | "WITHDRAWN";
  revision: number;
  created_at: string;
  updated_at: string;
  execution_available: false;
  decision_reason?: string;
}
export interface RetentionState {
  project_id: string;
  job_id: string;
  policy: RetentionPolicy;
  hold: RetentionHold;
  items: DeletionRequest[];
  next_cursor: string | null;
  execution_available: false;
}
export interface RetentionPreview {
  project_id: string;
  job_id: string;
  request_id: string | null;
  request_revision: number | null;
  categories: RetentionCategory[];
  preview_token: string;
  complete: boolean;
  active_work: boolean;
  hold: RetentionHold;
  policy_revision: number;
  job_revision: number;
  fingerprint: string;
  execution_available: false;
  external_provider_copies: "unknown";
  scope: "this_server_and_project_metadata";
  editor_depends_on_asr_original: boolean;
  observed_at: string;
  artifacts: Record<
    RetentionCategory,
    {
      local_files: number;
      local_bytes: number;
      metadata_records: number;
      retention_days: number | null;
      anchor_at: string | null;
      due_at: string | null;
      due: boolean | null;
    }
  >;
}
export interface RetentionAudit {
  request_id?: string;
  revision?: number;
  created_at: string;
  reason?: string;
  action?: string;
  actor_uid: string;
  after?: DeletionRequest;
  policy?: RetentionPolicy["policy"];
}
export const deletionStatus = {
  REQUESTED: "검토 대기",
  APPROVED: "승인 · 미실행",
  REJECTED: "거절",
  WITHDRAWN: "철회",
};

export const retentionReasons = {
  research_complete: "연구 종료",
  mistaken_upload: "잘못 올린 자료",
  consent_withdrawn: "동의 철회",
  other: "기타",
};
