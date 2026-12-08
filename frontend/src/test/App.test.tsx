import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { api } from "../services/api";
import type { AppUser, Project } from "../types";
vi.mock("../services/api", () => ({
  api: {
    health: vi.fn(),
    me: vi.fn(),
    projects: vi.fn(),
    project: vi.fn(),
    dashboardWork: vi.fn(),
    jobs: vi.fn(),
    uploadLimits: vi.fn(),
    runTranscript: vi.fn(),
    system: vi.fn(),
    transcript: vi.fn(),
    createProject: vi.fn(),
    members: vi.fn(),
    save: vi.fn(),
    download: vi.fn(),
    users: vi.fn(),
    approve: vi.fn(),
  },
}));
const user: AppUser = {
  uid: "local-researcher",
  display_name: "연구자",
  email: "local@example.invalid",
  role: "researcher",
  approved: true,
  mode: "mock",
};
const project: Project = {
  id: "p1",
  title: "힘과 운동",
  description: "",
  created_at: "2026-11-24T00:00:00Z",
  updated_at: "2026-11-24T00:00:00Z",
  owner_uid: user.uid,
  collaborator_uids: [],
  revision: 1,
  archived: false,
};
const segment = {
  id: "s1",
  start_ms: 0,
  end_ms: 6000,
  speaker: "화자 1",
  text: "어, 힘이 커지면 일정해져.",
  original_text: "어, 힘이 커지면 일정해져.",
  candidates: [{ provider: "Mock", text: "어, 힘이 커지면 일정해져." }],
  agreement: "AGREED" as const,
  status: "NEEDS_REVIEW" as const,
  revision: 1,
  reviewed_by: null,
  reasons: [],
};
beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/");
  localStorage.clear();
  sessionStorage.clear();
  vi.mocked(api.health).mockResolvedValue({
    status: "ok",
    mode: "mock",
    auth_mode: "mock",
  });
  vi.mocked(api.me).mockResolvedValue(user);
  vi.mocked(api.projects).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.system).mockResolvedValue({
    mode: "mock",
    auth_mode: "mock",
    external_calls_enabled: false,
    monthly_budget_krw: 500,
    services: [],
  });
  vi.mocked(api.transcript).mockResolvedValue({
    id: "demo",
    mode: "mock",
    title: "합성 담화",
    segments: [segment],
    edits: [],
  });
  vi.mocked(api.members).mockResolvedValue({ items: [] });
});
describe("간결한 작업 화면", () => {
  it("목록 밖 프로젝트의 전사 검토를 닫으면 같은 프로젝트 작업으로 돌아온다", async () => {
    vi.mocked(api.projects).mockResolvedValue({ items: [project], total: 101 });
    vi.mocked(api.dashboardWork).mockResolvedValue({
      items: [
        {
          id: "p2:j2:r2",
          kind: "run",
          project_id: "p2",
          job_id: "j2",
          run_id: "r2",
          project_title: "이전 연구",
          file_name: "이전-검토.wav",
          shared: false,
          archived: false,
          status: "SUCCEEDED",
          mode: "mock",
          created_at: "2026-12-01T00:00:00Z",
          updated_at: "2026-12-01T00:00:00Z",
          review: {
            state: "NEEDS_REVIEW",
            total_segments: 1,
            reviewed_segments: 0,
            reason: null,
          },
          can_open_review: true,
        },
      ],
      next_cursor: null,
      observed_at: "",
      scope: {
        archived: false,
        project_count: 2,
        enumeration_complete: true,
        ordering: "project_job_run_id",
        review_source: "active_server_saved_segments",
        max_overview_segments: 2000,
      },
    });
    vi.mocked(api.runTranscript).mockResolvedValue({
      id: "r2",
      mode: "mock",
      title: "이전 검토본",
      project_id: "p2",
      job_id: "j2",
      run_id: "r2",
      writable: true,
      segments: [segment],
      edits: [],
    });
    vi.mocked(api.project).mockResolvedValue({
      ...project,
      id: "p2",
      title: "이전 연구",
    });
    vi.mocked(api.jobs).mockImplementation(async (pid) => ({
      items:
        pid === "p2"
          ? [
              {
                id: "j2",
                project_id: "p2",
                owner_uid: user.uid,
                file_name: "이전-작업.wav",
                size_bytes: 1,
                sha256: "a".repeat(64),
                status: "FAILED",
                archived: false,
                uploaded_bytes: 0,
                revision: 1,
                created_at: "",
                expires_at: "",
                chunk_bytes: 4194304,
                error: null,
                audio: null,
              },
            ]
          : [],
    }));
    vi.mocked(api.uploadLimits).mockResolvedValue({
      max_bytes: 104857600,
      max_seconds: 7200,
    });
    render(<App />);
    fireEvent.click(
      await screen.findByRole("button", { name: "작업 모아보기" }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "전사 열기" }));
    await screen.findByText("이전 검토본");
    fireEvent.click(screen.getByRole("button", { name: "닫기" }));
    await screen.findByText("이전-작업.wav");
    expect(api.project).toHaveBeenCalledWith("p2");
    expect(window.location.hash).toContain("project=p2&job=j2");
    expect(screen.getByRole("combobox", { name: "프로젝트" })).toHaveValue(
      "p2",
    );
  });
  it("작업 모아보기에서 현재 목록 밖 프로젝트의 업로드로 이동한다", async () => {
    vi.mocked(api.dashboardWork).mockResolvedValue({
      items: [
        {
          id: "p2:j2:upload",
          kind: "upload",
          project_id: "p2",
          job_id: "j2",
          run_id: null,
          project_title: "이전 연구",
          file_name: "이전-업로드.wav",
          shared: false,
          archived: false,
          status: "FAILED",
          mode: null,
          created_at: "2026-12-01T00:00:00Z",
          updated_at: "2026-12-01T00:00:00Z",
          review: null,
          can_open_review: false,
        },
      ],
      next_cursor: null,
      observed_at: "",
      scope: {
        archived: false,
        project_count: 1,
        enumeration_complete: true,
        ordering: "project_job_run_id",
        review_source: "active_server_saved_segments",
        max_overview_segments: 2000,
      },
    });
    vi.mocked(api.project).mockResolvedValue({
      ...project,
      id: "p2",
      title: "이전 연구",
    });
    vi.mocked(api.jobs).mockResolvedValue({
      items: [
        {
          id: "j2",
          project_id: "p2",
          owner_uid: user.uid,
          file_name: "이전-업로드.wav",
          size_bytes: 1,
          sha256: "a".repeat(64),
          status: "FAILED",
          archived: false,
          uploaded_bytes: 0,
          revision: 1,
          created_at: "",
          expires_at: "",
          chunk_bytes: 4194304,
          error: null,
          audio: null,
        },
      ],
    });
    vi.mocked(api.uploadLimits).mockResolvedValue({
      max_bytes: 104857600,
      max_seconds: 7200,
    });
    render(<App />);
    fireEvent.click(
      await screen.findByRole("button", { name: "작업 모아보기" }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "작업 보기" }));
    await waitFor(() =>
      expect(window.location.hash).toContain("project=p2&job=j2"),
    );
    expect(api.project).toHaveBeenCalledWith("p2");
    expect(await screen.findByText("이전-업로드.wav")).toBeVisible();
    expect(api.jobs).toHaveBeenCalledWith("p2");
  });
  it("프로젝트와 샘플 작업을 바로 보여 준다", async () => {
    render(<App />);
    expect(await screen.findByText("프로젝트가 없습니다.")).toBeVisible();
    expect(screen.getByText("체험 모드")).toBeVisible();
    expect(screen.queryByText(/전사에 쏟던 시간/)).not.toBeInTheDocument();
  });
  it("프로젝트를 생성한다", async () => {
    render(<App />);
    await screen.findByText("프로젝트가 없습니다.");
    fireEvent.click(screen.getByRole("button", { name: "새 프로젝트" }));
    fireEvent.change(screen.getByLabelText("제목"), {
      target: { value: "힘과 운동" },
    });
    vi.mocked(api.createProject).mockResolvedValue(project);
    vi.mocked(api.projects).mockResolvedValue({ items: [project], total: 1 });
    fireEvent.submit(screen.getByLabelText("제목").closest("form")!);
    expect(
      await screen.findByRole("heading", { name: "힘과 운동" }),
    ).toBeVisible();
    expect(api.createProject).toHaveBeenCalledWith("힘과 운동", "");
  });
  it("초안을 저장하고 확인한다", async () => {
    vi.mocked(api.save).mockResolvedValue({
      ...segment,
      text: "어, 그대로 보존해.",
      revision: 2,
    });
    render(<App />);
    await screen.findByText("프로젝트가 없습니다.");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "검토하기" })).toBeEnabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "검토하기" }));
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "어, 그대로 보존해." },
    });
    expect(screen.getByText("초안 보관 중 · 저장 필요")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByText("저장됨")).toBeVisible();
    expect(
      localStorage.getItem("sciencetalk-v2-mock-local-researcher-s1"),
    ).toBeNull();
  });
  it("다른 계정의 초안을 불러오지 않는다", async () => {
    localStorage.setItem(
      "sciencetalk-v2-mock-other-s1",
      JSON.stringify({ text: "다른 사용자 비공개 초안", revision: 1 }),
    );
    render(<App />);
    await screen.findByText("프로젝트가 없습니다.");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "검토하기" })).toBeEnabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "검토하기" }));
    expect(screen.getByLabelText("전사문")).toHaveValue(segment.text);
  });
  it("로그아웃하면 프로젝트를 숨긴다", async () => {
    vi.mocked(api.projects).mockResolvedValue({ items: [project], total: 1 });
    render(<App />);
    await screen.findByRole("heading", { name: project.title });
    fireEvent.click(screen.getByRole("button", { name: "로그아웃" }));
    expect(
      await screen.findByRole("button", { name: "체험 시작" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("heading", { name: project.title }),
    ).not.toBeInTheDocument();
  });
});
describe("인증과 승인", () => {
  it("승인 대기는 프로젝트 API를 호출하지 않는다", async () => {
    vi.mocked(api.me).mockResolvedValue({
      ...user,
      role: "pending",
      approved: false,
    });
    render(<App />);
    expect(
      await screen.findByRole("heading", { name: "승인 대기" }),
    ).toBeVisible();
    expect(api.projects).not.toHaveBeenCalled();
    expect(api.transcript).not.toHaveBeenCalled();
  });
  it("승인 후 작업 공간으로 전환한다", async () => {
    vi.mocked(api.me)
      .mockResolvedValueOnce({ ...user, role: "pending", approved: false })
      .mockResolvedValue(user);
    render(<App />);
    await screen.findByRole("heading", { name: "승인 대기" });
    fireEvent.click(screen.getByRole("button", { name: "승인 상태 확인" }));
    expect(await screen.findByText("프로젝트가 없습니다.")).toBeVisible();
  });
  it("관리자에게만 승인 메뉴를 표시한다", async () => {
    vi.mocked(api.me).mockResolvedValue({ ...user, role: "admin" });
    vi.mocked(api.users).mockResolvedValue({
      items: [
        {
          ...user,
          uid: "pending",
          display_name: "신규 연구자",
          role: "pending",
          approved: false,
        },
      ],
      next_offset: null,
    });
    vi.mocked(api.approve).mockResolvedValue({
      ...user,
      uid: "pending",
      display_name: "신규 연구자",
    });
    render(<App />);
    await screen.findByText("프로젝트가 없습니다.");
    fireEvent.click(screen.getByRole("button", { name: "사용자 승인" }));
    fireEvent.change(await screen.findByLabelText("신규 연구자 권한"), {
      target: { value: "researcher" },
    });
    await waitFor(() =>
      expect(api.approve).toHaveBeenCalledWith("pending", "researcher"),
    );
  });
  it("서버 연결 실패를 표시한다", async () => {
    vi.mocked(api.health).mockRejectedValue(new Error("서버 연결 실패"));
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "서버 연결 실패",
    );
    expect(
      screen.queryByRole("button", { name: "새 프로젝트" }),
    ).not.toBeInTheDocument();
  });
});
