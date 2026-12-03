import type { ReviewContext } from "./index";
export type StudyCondition =
  | "cloudflare"
  | "google"
  | "openrouter"
  | "consensus"
  | "assisted_review";
export type TimingAction =
  | "heartbeat"
  | "pause"
  | "resume"
  | "finish"
  | "exclude"
  | "include";
export interface TimingSession extends ReviewContext {
  id: string;
  owner_uid: string;
  owner_name: string;
  condition: StudyCondition;
  state: "RUNNING" | "PAUSED" | "COMPLETED" | "EXCLUDED";
  revision: number;
  active_ms: number;
  excluded_gap_ms: number;
  interruption_count: number;
  started_at: string;
  updated_at: string;
  finished_at?: string;
  last_reason?: string;
  needs_confirmation: boolean;
  measurement: "manual_server_confirmed_intervals";
  reference: {
    mode: "live" | "mock";
    source_sha256: string;
    result_hashes: Record<string, string>;
    run_revision: number;
  };
}
export type TimingActive = Omit<
  TimingSession,
  "reference" | "owner_name" | "last_reason"
>;
export interface TimingPage {
  items: TimingSession[];
  next_cursor: string | null;
  can_measure: boolean;
  can_manage: boolean;
  available_conditions: StudyCondition[];
  own_active: TimingActive | null;
  heartbeat_seconds: number;
  maximum_gap_seconds: number;
  access_limited?: boolean;
}
export interface TimingCommand {
  request_id: string;
  expected_revision: number;
  action: TimingAction;
  reason?: string;
}
export interface TimingEvent {
  id: string;
  action: TimingAction | "start";
  actor_uid: string;
  created_at: string;
  before_revision: number;
  after_revision: number;
  credited_ms: number;
  excluded_gap_ms: number;
  reason: string;
}
export interface TimingHistory {
  items: TimingEvent[];
  next_cursor: string | null;
}
