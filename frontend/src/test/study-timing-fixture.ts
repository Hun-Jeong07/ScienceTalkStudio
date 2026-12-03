import type { TimingPage, TimingSession } from "../types/study-timing";
export const timingContext = { project_id: "p", job_id: "j", run_id: "r" };
export const timingSession: TimingSession = {
  ...timingContext,
  id: "timing1",
  owner_uid: "owner",
  owner_name: "연구자",
  condition: "assisted_review",
  state: "RUNNING",
  revision: 1,
  active_ms: 0,
  excluded_gap_ms: 0,
  interruption_count: 0,
  started_at: "2026-12-02T00:00:00Z",
  updated_at: "2026-12-02T00:00:00Z",
  needs_confirmation: false,
  measurement: "manual_server_confirmed_intervals",
  reference: {
    mode: "live",
    source_sha256: "a".repeat(64),
    result_hashes: { cloudflare: "b".repeat(64) },
    run_revision: 5,
  },
};
export const timingPage: TimingPage = {
  items: [],
  next_cursor: null,
  can_measure: true,
  can_manage: true,
  available_conditions: ["cloudflare", "assisted_review"],
  own_active: null,
  heartbeat_seconds: 30,
  maximum_gap_seconds: 90,
};
