export type AuditView = "all" | "denied" | "errors" | "pending";
export interface AccessEvent {
  seq: number;
  event_id: string;
  started: number;
  expires: number;
  finished: number | null;
  method: string;
  stage: "STARTED" | "HEADERS";
  action: string;
  actor_ref: string | null;
  role: "admin" | "researcher" | "collaborator" | "pending" | null;
  approved: number | null;
  project_ref: string | null;
  job_ref: string | null;
  run_ref: string | null;
  status: number | null;
}
export interface AccessPage {
  items: AccessEvent[];
  next_cursor: string | null;
  scope: "mine" | "admin";
  policy: {
    enabled: boolean;
    retention_days: number | null;
    authority_configured: boolean;
    storage: "server_private_sqlite";
    auth_mode: "mock" | "emulator" | "firebase";
    app_check: "not_configured";
    completion_scope: "response_headers";
    last_error: string | null;
  };
}
