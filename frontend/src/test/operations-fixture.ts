import type {
  CloudflareEstimate,
  MetadataPage,
  OperationalRow,
  OperationsDashboard,
  PolicySnapshot,
  UsagePolicy,
} from "../types/operations";
export const usagePolicy: UsagePolicy = {
  monthly_budget_krw: 500,
  cloudflare_paused: false,
  daily_calls: 240,
  daily_seconds: 7200,
  monthly_calls: 7440,
  monthly_seconds: 223200,
  user_daily_calls: 240,
  user_daily_seconds: 7200,
  api_per_minute: 300,
  analysis_per_minute: 60,
  create_per_minute: 30,
};
export const policySnapshot: PolicySnapshot = {
  revision: 0,
  policy: usagePolicy,
  effective: usagePolicy,
  hard_limits: { ...usagePolicy, api_per_minute: 600, create_per_minute: 60 },
  updated_at: null,
  additional_paid_integrations_enabled: false,
  actual_monthly_charge_krw: null,
  remaining_budget_krw: null,
};
export const usageMonth = new Date().toISOString().slice(0, 7);
export const usageJob: OperationalRow = {
  project_id: "p",
  job_id: "j",
  owner_uid: "u",
  status: "READY",
  created_at: `${usageMonth}-01T00:00:00Z`,
  updated_at: `${usageMonth}-01T00:00:00Z`,
  size_bytes: 1048576,
  duration_seconds: 120,
};
export const usageRun: OperationalRow = {
  ...usageJob,
  status: "FAILED",
  run_id: "r",
  mode: "live",
  external_asr_calls: 2,
  provider_charge_krw: null,
  error_code: "RESULT_UNCONFIRMED",
  providers: {
    cloudflare: { status: "UNKNOWN", completed_chunks: 1, total_chunks: 2 },
  },
};
export const usageDashboard: OperationsDashboard = {
  month: usageMonth,
  timezone: "UTC",
  today_utc: `${usageMonth}-01`,
  observed_at: `${usageMonth}-01T00:00:00Z`,
  policy: policySnapshot,
  local_reservations: {
    day_calls: 2,
    day_seconds: 60,
    month_calls: 2,
    month_seconds: 60,
    legacy_unattributed_calls: 1,
  },
  reservation_scope: "this_server_auth_project_and_configured_account_only",
  provider_bill_krw: null,
  provider_remaining_free_neurons: null,
  firestore_actual_usage: null,
  connections: {
    firebase: "firebase",
    cloudflare: "configured",
    google_stt: "not_connected",
    openrouter: "not_connected",
  },
  reference: {
    checked_at: "2026-12-01",
    cloudflare: {
      model: "@cf/openai/whisper-large-v3-turbo",
      neurons_per_audio_minute: "46.63",
      unit_usd_per_audio_minute: "0.000513",
      unit_price_source:
        "https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/",
      source: "https://developers.cloudflare.com/workers-ai/platform/pricing/",
      free_neurons_per_day: 10000,
      reset_timezone: "UTC",
      condition: "Workers Free, account-wide",
    },
    firestore: {
      source: "https://firebase.google.com/docs/firestore/quotas",
      free_reads_per_day: 50000,
      free_writes_per_day: 20000,
      free_deletes_per_day: 20000,
      free_storage_gib: 1,
      free_egress_gib_per_month: 10,
      reset_timezone: "America/Los_Angeles",
      condition: "One eligible free database",
    },
  },
};
export const metadataPage = (
  kind: "jobs" | "runs",
  items: OperationalRow[] = kind === "jobs" ? [usageJob] : [usageRun],
  next_cursor: string | null = null,
): MetadataPage => ({
  kind,
  items,
  next_cursor,
  observed_at: usageDashboard.observed_at,
  scope: "stored_metadata_by_document_path",
  scanned_documents: items.length,
  atomic_snapshot: false,
});
export const usageEstimate: CloudflareEstimate = {
  observed_at: usageDashboard.observed_at,
  allowed_by_local_limits: true,
  reason: null,
  planned_calls: 2,
  rounded_audio_seconds: 31,
  estimated_neurons: "24.10",
  tariff_equivalent_usd: "0.000266",
  estimated_net_charge_krw: null,
  provider_remaining_free_neurons: null,
  reservation_scope: "dispatch_only_not_whole_job",
  reference: usageDashboard.reference.cloudflare,
  checked_at: "2026-12-01",
};
