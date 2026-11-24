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
