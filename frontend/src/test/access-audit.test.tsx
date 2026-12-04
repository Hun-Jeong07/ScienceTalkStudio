import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import AccessAuditPanel from "../components/AccessAuditPanel";
import { api } from "../services/api";
import type { AccessPage } from "../types/access-audit";

vi.mock("../services/api", () => ({ api: { accessAudit: vi.fn() } }));
const page: AccessPage = {
  items: [
    {
      seq: 1,
      event_id: "event1",
      started: 1796342400,
      expires: 1796947200,
      finished: 1796342401,
      method: "GET",
      stage: "HEADERS",
      action: "PROJECT",
      actor_ref: "a".repeat(64),
      role: "researcher",
      approved: 1,
      project_ref: "b".repeat(64),
      job_ref: null,
      run_ref: null,
      status: 200,
    },
  ],
  next_cursor: null,
  scope: "mine",
  policy: {
    enabled: true,
    retention_days: 7,
    authority_configured: true,
    storage: "server_private_sqlite",
    auth_mode: "emulator",
    app_check: "not_configured",
    completion_scope: "response_headers",
    last_error: null,
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.accessAudit).mockResolvedValue(page);
});
async function open(admin = false) {
  fireEvent.click(
    screen.getByRole("button", { name: admin ? "접근 기록" : "내 접근 기록" }),
  );
  await screen.findByText("프로젝트");
}

it("명시적으로 열 때만 본인 범위 기록을 조회하고 헤더 관측 한계를 알린다", async () => {
  render(<AccessAuditPanel />);
  expect(api.accessAudit).not.toHaveBeenCalled();
  await open();
  expect(api.accessAudit).toHaveBeenCalledWith(
    "mine",
    "all",
    "",
    expect.any(AbortSignal),
  );
  expect(screen.getByText("본인 · 대상 bbbbbbbbbbbb")).toBeVisible();
  expect(screen.getByText(/다운로드 완료를 뜻하지 않습니다/)).toBeVisible();
  expect(screen.getByText(/7일 보존/)).toBeVisible();
});

it("비활성 상태에서 합성 예시를 보아도 수집 설정이나 API를 바꾸지 않는다", async () => {
  vi.mocked(api.accessAudit).mockResolvedValue({
    ...page,
    items: [],
    policy: { ...page.policy, enabled: false, retention_days: null },
  });
  render(<AccessAuditPanel />);
  fireEvent.click(screen.getByRole("button", { name: "내 접근 기록" }));
  await screen.findByText("접근 기록 수집 꺼짐 · 설정 변경 없음");
  fireEvent.click(screen.getByRole("button", { name: "합성 예시 보기" }));
  expect(screen.getByText(/합성 예시 · 실제 접근 기록 아님/)).toBeVisible();
  fireEvent.change(screen.getByLabelText("접근 기록 필터"), {
    target: { value: "denied" },
  });
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  expect(screen.getByText(/HTTP 404/)).toBeVisible();
  expect(api.accessAudit).toHaveBeenCalledTimes(1);
});

it("관리 범위와 필터를 구분하고 다음 커서로 합치며 중복을 제거한다", async () => {
  vi.mocked(api.accessAudit)
    .mockResolvedValueOnce({ ...page, scope: "admin", next_cursor: "cursor" })
    .mockResolvedValueOnce({
      ...page,
      scope: "admin",
      items: [
        page.items[0],
        { ...page.items[0], seq: 2, event_id: "event2", status: 403 },
      ],
    });
  render(<AccessAuditPanel scope="admin" />);
  await open(true);
  fireEvent.click(screen.getByRole("button", { name: "기록 더 불러오기" }));
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(2));
  expect(api.accessAudit).toHaveBeenLastCalledWith(
    "admin",
    "all",
    "cursor",
    expect.any(AbortSignal),
  );
  vi.mocked(api.accessAudit).mockResolvedValue({
    ...page,
    scope: "admin",
    items: [],
  });
  fireEvent.change(screen.getByLabelText("접근 기록 필터"), {
    target: { value: "errors" },
  });
  await screen.findByText("표시할 접근 기록이 없습니다.");
  expect(api.accessAudit).toHaveBeenLastCalledWith(
    "admin",
    "errors",
    "",
    expect.any(AbortSignal),
  );
});

it("권한/저장소 오류에서는 이전 기록을 비우고 자동 재시도하지 않는다", async () => {
  render(<AccessAuditPanel />);
  await open();
  vi.mocked(api.accessAudit).mockRejectedValue(new Error("기록 조회 거절"));
  fireEvent.click(screen.getByRole("button", { name: "기록 새로고침" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("기록 조회 거절");
  expect(screen.queryByText("프로젝트")).not.toBeInTheDocument();
  expect(api.accessAudit).toHaveBeenCalledTimes(2);
});

it("언마운트 후 늦은 응답은 폐기한다", async () => {
  let finish!: (value: AccessPage) => void;
  vi.mocked(api.accessAudit).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const view = render(<AccessAuditPanel />);
  fireEvent.click(screen.getByRole("button", { name: "내 접근 기록" }));
  const signal = vi.mocked(api.accessAudit).mock.calls[0][3];
  view.unmount();
  expect(signal?.aborted).toBe(true);
  await act(async () => finish(page));
  expect(screen.queryByText("프로젝트")).not.toBeInTheDocument();
});

it("기록 저장 문제와 응답 미확인을 성공으로 표현하지 않는다", async () => {
  vi.mocked(api.accessAudit).mockResolvedValue({
    ...page,
    items: [
      {
        ...page.items[0],
        stage: "STARTED",
        action: "PENDING",
        status: null,
        finished: null,
      },
    ],
    policy: { ...page.policy, last_error: "STORAGE" },
  });
  render(<AccessAuditPanel />);
  fireEvent.click(screen.getByRole("button", { name: "내 접근 기록" }));
  await screen.findByRole("alert");
  expect(screen.getByText(/응답 미확인 목록/)).toBeVisible();
  expect(screen.getByText(/GET · 응답 미확인/)).toBeVisible();
  expect(screen.queryByText(/HTTP 200/)).not.toBeInTheDocument();
});
