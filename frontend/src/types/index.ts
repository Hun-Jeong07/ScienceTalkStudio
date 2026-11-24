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
  start_ms: number;
  end_ms: number;
  speaker: string;
  text: string;
  original_text: string;
  candidates: { provider: string; text: string }[];
  agreement: "AGREED" | "DISAGREEMENT";
  status: "NEEDS_REVIEW" | "REVIEWED" | "UNRESOLVED";
  revision: number;
  reviewed_by: string | null;
  reasons: string[];
}
export interface Transcript {
  id: string;
  title: string;
  mode: "mock";
  segments: Segment[];
  edits: unknown[];
}
export interface System {
  mode: "mock";
  auth_mode: AuthMode;
  external_calls_enabled: boolean;
  monthly_budget_krw: number;
  services: { name: string; status: string }[];
}
export type SegmentDraft = Pick<
  Segment,
  "revision" | "text" | "speaker" | "status"
>;

export interface AudioJob {
  id: string;
  project_id: string;
  owner_uid: string;
  file_name: string;
  size_bytes: number;
  sha256: string;
  status:
    | "UPLOADING"
    | "VALIDATING"
    | "READY"
    | "FAILED"
    | "CANCELLED"
    | "EXPIRED";
  uploaded_bytes: number;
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
  } | null;
}
