export interface UsagePolicy {
  monthly_budget_krw: number;
  cloudflare_paused: boolean;
  daily_calls: number;
  daily_seconds: number;
  monthly_calls: number;
  monthly_seconds: number;
  user_daily_calls: number;
  user_daily_seconds: number;
  api_per_minute: number;
  analysis_per_minute: number;
  create_per_minute: number;
}
export interface PolicySnapshot {
  revision: number;
  policy: UsagePolicy;
  effective: UsagePolicy;
  hard_limits: UsagePolicy;
  updated_at: string | null;
  additional_paid_integrations_enabled: false;
  actual_monthly_charge_krw: null;
  remaining_budget_krw: null;
}
export interface PolicyRequest {
  request_id: string;
  expected_revision: number;
  policy: UsagePolicy;
  reason: string;
}
export interface PolicyEvent {
  request_id: string;
  revision: number;
  parent_revision: number;
  policy: UsagePolicy;
  reason: string;
  actor_uid: string;
  created_at: string;
}
export interface OperationalRow {
  project_id: string;
  job_id: string;
  owner_uid: string | null;
  status: string;
  created_at: string | null;
  updated_at: string | null;
  size_bytes?: number | null;
  duration_seconds?: number | null;
  run_id?: string;
  mode?: "mock" | "live" | "unknown";
  external_asr_calls?: number | null;
  provider_charge_krw?: number | null;
  error_code?: string | null;
  providers?: Record<
    string,
    {
      status: string;
      completed_chunks: number | null;
      total_chunks: number | null;
    }
  >;
  invalid_fields?: string[];
}
export type MetadataKind = "jobs" | "runs";
export interface MetadataPage {
  kind: MetadataKind;
  items: OperationalRow[];
  next_cursor: string | null;
  observed_at: string;
  scope: "stored_metadata_by_document_path";
  scanned_documents: number;
  atomic_snapshot: false;
}
export interface UsageReference {
  checked_at: string;
  cloudflare: {
    model: string;
    neurons_per_audio_minute: string;
    unit_usd_per_audio_minute: string;
    unit_price_source: string;
    source: string;
    free_neurons_per_day: number;
    reset_timezone: string;
    condition: string;
  };
  firestore: {
    source: string;
    free_reads_per_day: number;
    free_writes_per_day: number;
    free_deletes_per_day: number;
    free_storage_gib: number;
    free_egress_gib_per_month: number;
    reset_timezone: string;
    condition: string;
  };
}
export interface OperationsDashboard {
  month: string;
  timezone: "UTC";
  today_utc: string;
  observed_at: string;
  policy: PolicySnapshot;
  local_reservations: {
    day_calls: number | null;
    day_seconds: number | null;
    month_calls: number;
    month_seconds: number;
    legacy_unattributed_calls: number;
  };
  reservation_scope: string;
  provider_bill_krw: null;
  provider_remaining_free_neurons: null;
  firestore_actual_usage: null;
  reference: UsageReference;
  connections: {
    firebase: string;
    cloudflare: string;
    google_stt: string;
    openrouter: string;
  };
}
export interface CloudflareEstimate {
  segmentation_plan?: import("./index").ASRPlan;
  observed_at: string;
  allowed_by_local_limits: boolean;
  reason: string | null;
  planned_calls: number;
  rounded_audio_seconds: number;
  estimated_neurons: string;
  tariff_equivalent_usd: string;
  estimated_net_charge_krw: null;
  provider_remaining_free_neurons: null;
  reservation_scope: "dispatch_only_not_whole_job";
  reference: UsageReference["cloudflare"];
  checked_at: string;
}
