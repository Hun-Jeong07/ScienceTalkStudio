export interface WorkRow {
  id: string;
  kind: "upload" | "run";
  project_id: string;
  job_id: string;
  run_id: string | null;
  project_title: string;
  file_name: string;
  shared: boolean;
  archived: boolean;
  status: string;
  mode: "mock" | "live" | null;
  created_at: string;
  updated_at: string;
  can_open_review: boolean;
  review: {
    state: "REVIEWED" | "NEEDS_REVIEW" | "NOT_AVAILABLE" | "UNAVAILABLE";
    total_segments: number | null;
    reviewed_segments: number | null;
    reason: string | null;
  } | null;
}

export interface WorkPage {
  items: WorkRow[];
  next_cursor: string | null;
  observed_at: string;
  scope: {
    archived: boolean;
    project_count: number;
    enumeration_complete: boolean;
    ordering: "project_job_run_id";
    review_source: "active_server_saved_segments";
    max_overview_segments: number;
  };
}
