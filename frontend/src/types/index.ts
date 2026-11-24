export interface Project {
  id: string;
  title: string;
  description: string;
  created_at: string;
  owner_uid: string;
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
  external_calls_enabled: boolean;
  monthly_budget_krw: number;
  services: { name: string; status: string }[];
}
export type SegmentDraft = Pick<
  Segment,
  "revision" | "text" | "speaker" | "status"
>;
