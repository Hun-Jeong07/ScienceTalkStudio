import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { api } from "../services/api";

vi.mock("../services/api", () => ({
  api: {
    health: vi.fn(),
    projects: vi.fn(),
    system: vi.fn(),
    transcript: vi.fn(),
    createProject: vi.fn(),
    save: vi.fn(),
    download: vi.fn(),
  },
}));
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
  vi.mocked(api.health).mockResolvedValue({ status: "ok", mode: "mock" });
  vi.mocked(api.projects).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.system).mockResolvedValue({
    mode: "mock",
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
});
describe("로컬 연구 흐름", () => {
  it("Mock 표시와 빈 프로젝트를 보여 준다", async () => {
    render(<App />);
    expect(
      await screen.findByText("첫 연구 공간을 만들어 보세요"),
    ).toBeVisible();
    await waitFor(() =>
      expect(screen.getByText("로컬 API 연결됨")).toBeVisible(),
    );
    expect(screen.getByText("MOCK MODE")).toBeVisible();
  });
  it("프로젝트를 생성하고 목록에 표시한다", async () => {
    vi.mocked(api.createProject).mockResolvedValue({
      id: "p1",
      title: "힘과 운동",
      description: "",
      owner_uid: "local",
      created_at: new Date().toISOString(),
    });
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "새 프로젝트" })).toBeEnabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "새 프로젝트" }));
    fireEvent.change(screen.getByLabelText("프로젝트 제목"), {
      target: { value: "힘과 운동" },
    });
    fireEvent.submit(screen.getByLabelText("프로젝트 제목").closest("form")!);
    expect(
      await screen.findByRole("heading", { name: "힘과 운동" }),
    ).toBeVisible();
    expect(api.createProject).toHaveBeenCalledWith("힘과 운동", "");
  });
  it("발화 수정 후 서버 확인을 거쳐 저장 표시한다", async () => {
    vi.mocked(api.save).mockResolvedValue({
      ...segment,
      text: "어, 그대로 보존해.",
      revision: 2,
    });
    render(<App />);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "샘플 전사문 검토하기" }),
      ).toBeEnabled(),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "샘플 전사문 검토하기" }),
    );
    fireEvent.change(screen.getByLabelText("연구자 전사문"), {
      target: { value: "어, 그대로 보존해." },
    });
    expect(screen.getByText(/브라우저에 초안/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByText("로컬 서버에 저장 완료")).toBeVisible();
    expect(api.save).toHaveBeenCalledWith(
      "s1",
      expect.objectContaining({ text: "어, 그대로 보존해.", revision: 1 }),
    );
  });
  it("API 실패를 성공 상태로 표시하지 않는다", async () => {
    vi.mocked(api.health).mockRejectedValue(new Error("offline"));
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "로컬 API에 연결할 수 없습니다",
    );
    expect(screen.getByRole("button", { name: "새 프로젝트" })).toBeDisabled();
  });
});
