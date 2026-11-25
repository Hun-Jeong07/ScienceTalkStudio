import type {
  AppUser,
  AudioJob,
  TranscriptionRun,
  RunScenario,
  ProviderKey,
  ProviderResult,
  AuthMode,
  Member,
  Project,
  Segment,
  SegmentDraft,
  System,
  Transcript,
} from "../types";
import { getToken } from "./auth-token";
const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
async function response(
  path: string,
  init: RequestInit = {},
  refresh = false,
): Promise<Response> {
  const token = await getToken(refresh);
  const result = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });
  if (result.status === 401 && token && !refresh)
    return response(path, init, true);
  if (!result.ok) {
    const error = await result.json().catch(() => ({}));
    if (result.status === 401 && token)
      window.dispatchEvent(new Event("sciencetalk:unauthorized"));
    throw new ApiError(
      typeof error.detail === "string"
        ? error.detail
        : `요청 실패 (${result.status})`,
      result.status,
    );
  }
  return result;
}
async function request<T>(path: string, init: RequestInit = {}) {
  return (await response(path, init)).json() as Promise<T>;
}
const body = (data: unknown) => JSON.stringify(data);
export const api = {
  createCloudflareRun: (job: AudioJob, requestId: string) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/runs/cloudflare`,
      {
        method: "POST",
        body: body({
          request_id: requestId,
          consent: "cloudflare_authorized_non_student",
        }),
      },
    ),
  runs: (project: string, job: string) =>
    request<{ items: TranscriptionRun[] }>(
      `/api/v1/projects/${encodeURIComponent(project)}/jobs/${job}/runs`,
    ),
  createRun: (
    job: AudioJob,
    data: { request_id: string; scenario: RunScenario; retry_of?: string },
  ) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/runs`,
      { method: "POST", body: body(data) },
    ),
  cancelRun: (run: TranscriptionRun) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${run.job_id}/runs/${run.id}/cancel`,
      { method: "POST" },
    ),
  runResult: (run: TranscriptionRun, provider: ProviderKey) =>
    request<ProviderResult>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${run.job_id}/runs/${run.id}/results/${provider}`,
    ),
  jobs: (project: string) =>
    request<{ items: AudioJob[] }>(
      `/api/v1/projects/${encodeURIComponent(project)}/jobs`,
    ),
  uploadLimits: (project: string) =>
    request<{ max_bytes: number; max_seconds: number }>(
      `/api/v1/projects/${encodeURIComponent(project)}/jobs/limits`,
    ),
  createUpload: (
    project: string,
    data: {
      request_id: string;
      file_name: string;
      size_bytes: number;
      sha256: string;
      consent: "authorized_non_student";
    },
  ) =>
    request<AudioJob>(`/api/v1/projects/${encodeURIComponent(project)}/jobs`, {
      method: "POST",
      body: body(data),
    }),
  uploadChunk: (
    job: AudioJob,
    offset: number,
    data: Blob,
    signal: AbortSignal,
  ) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/audio?offset=${offset}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        body: data,
        signal,
      },
    ),
  completeUpload: (job: AudioJob) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/complete`,
      { method: "POST" },
    ),
  cancelUpload: (job: AudioJob) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/cancel`,
      { method: "POST" },
    ),
  health: () =>
    request<{ status: string; mode: string; auth_mode: AuthMode }>("/health"),
  me: () => request<AppUser>("/api/v1/me"),
  projects: (archived = false, offset = 0) =>
    request<{ items: Project[]; total: number }>(
      `/api/v1/projects?limit=100&offset=${offset}&archived=${archived}`,
    ),
  createProject: (title: string, description: string) =>
    request<Project>("/api/v1/projects", {
      method: "POST",
      body: body({ title, description }),
    }),
  updateProject: (p: Project, title: string, description: string) =>
    request<Project>(`/api/v1/projects/${p.id}`, {
      method: "PATCH",
      body: body({ title, description, revision: p.revision }),
    }),
  archiveProject: (p: Project) =>
    request<Project>(`/api/v1/projects/${p.id}`, {
      method: "DELETE",
      body: body({ revision: p.revision }),
    }),
  restoreProject: (p: Project) =>
    request<Project>(`/api/v1/projects/${p.id}/restore`, {
      method: "POST",
      body: body({ revision: p.revision }),
    }),
  members: (p: Project) =>
    request<{ items: Member[] }>(`/api/v1/projects/${p.id}/members`),
  invite: (p: Project, email: string) =>
    request<Project>(`/api/v1/projects/${p.id}/collaborators`, {
      method: "POST",
      body: body({ email, revision: p.revision }),
    }),
  removeMember: (p: Project, uid: string) =>
    request<Project>(
      `/api/v1/projects/${p.id}/collaborators/${encodeURIComponent(uid)}`,
      { method: "DELETE", body: body({ revision: p.revision }) },
    ),
  users: (offset = 0) =>
    request<{ items: AppUser[]; next_offset: number | null }>(
      `/api/v1/admin/users?limit=20&offset=${offset}`,
    ),
  approve: (uid: string, role: "researcher" | "collaborator" | "pending") =>
    request<AppUser>(`/api/v1/admin/users/${encodeURIComponent(uid)}`, {
      method: "PATCH",
      body: body({ role }),
    }),
  transcript: () => request<Transcript>("/api/v1/transcripts/demo"),
  system: () => request<System>("/api/v1/system"),
  save: (id: string, draft: SegmentDraft) =>
    request<Segment>(
      `/api/v1/transcripts/demo/segments/${encodeURIComponent(id)}`,
      { method: "PATCH", body: body(draft) },
    ),
  async download(format: "txt" | "csv" | "json") {
    const result = await response(`/api/v1/exports/demo?format=${format}`);
    const url = URL.createObjectURL(await result.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `sciencetalk-mock.${format}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};
