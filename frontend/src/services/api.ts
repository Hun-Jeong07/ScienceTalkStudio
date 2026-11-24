import type {
  Project,
  Segment,
  SegmentDraft,
  System,
  Transcript,
} from "../types";

const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
// 개발 전용 공개 토큰. Firebase 연동 전에는 운영 모드를 제공하지 않습니다.
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      Authorization: "Bearer mock-researcher",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(
      typeof error.detail === "string"
        ? error.detail
        : `요청을 처리하지 못했습니다 (${response.status}).`,
    );
  }
  return response.json();
}
export const api = {
  health: () => request<{ status: string; mode: string }>("/health"),
  projects: () =>
    request<{ items: Project[]; total: number }>("/api/v1/projects?limit=100"),
  createProject: (title: string, description: string) =>
    request<Project>("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify({ title, description }),
    }),
  transcript: () => request<Transcript>("/api/v1/transcripts/demo"),
  system: () => request<System>("/api/v1/system"),
  save: (id: string, draft: SegmentDraft) =>
    request<Segment>(`/api/v1/transcripts/demo/segments/${id}`, {
      method: "PATCH",
      body: JSON.stringify(draft),
    }),
  async download(format: "txt" | "csv" | "json") {
    const response = await fetch(
      `${base}/api/v1/exports/demo?format=${format}`,
      { headers: { Authorization: "Bearer mock-researcher" } },
    );
    if (!response.ok)
      throw new Error("다운로드에 실패했습니다. 다시 시도하세요.");
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `sciencetalk-mock.${format}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};
