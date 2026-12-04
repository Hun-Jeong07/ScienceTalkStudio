import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import WorkDashboard from "../features/projects/WorkDashboard";
import { api, ApiError } from "../services/api";
import type { WorkPage, WorkRow } from "../types/dashboard";

vi.mock("../services/api", async (original) => {
  const actual = await original<typeof import("../services/api")>();
  return { ApiError: actual.ApiError, api: { dashboardWork: vi.fn() } };
});
const row: WorkRow = {
  id: "p:j:r",
  kind: "run",
  project_id: "p",
  job_id: "j",
  run_id: "r",
  project_title: "과학 탐구",
  file_name: "합성.wav",
  shared: false,
  archived: false,
  status: "SUCCEEDED",
  mode: "mock",
  created_at: "2026-12-01T01:00:00Z",
  updated_at: "2026-12-01T02:00:00Z",
  can_open_review: true,
  review: {
    state: "NEEDS_REVIEW",
    total_segments: 6,
    reviewed_segments: 1,
    reason: null,
  },
};
const page: WorkPage = {
  items: [row],
  next_cursor: null,
  observed_at: "2026-12-04T00:00:00Z",
  scope: {
    archived: false,
    project_count: 2,
    enumeration_complete: true,
    ordering: "project_job_run_id",
    review_source: "active_server_saved_segments",
    max_overview_segments: 2000,
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.dashboardWork).mockResolvedValue(page);
});
const mount = () => {
  const review = vi.fn(),
    jobs = vi.fn();
  const view = render(
    <WorkDashboard archived={false} onOpenReview={review} onOpenJobs={jobs} />,
  );
  return { ...view, review, jobs };
};
async function open() {
  fireEvent.click(screen.getByRole("button", { name: "작업 모아보기" }));
  await screen.findByText("합성.wav");
}

it("명시적으로 열기 전에는 요청하지 않고 합성·저장 검토 현황과 편집기 이동을 보여준다", async () => {
  const view = mount();
  expect(api.dashboardWork).not.toHaveBeenCalled();
  await open();
  expect(screen.getByText(/과학 탐구 · 합성 결과/)).toBeVisible();
  expect(screen.getByText("검토 1/6개 발화")).toBeVisible();
  expect(screen.getByText(/목록 확인 완료/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "전사 열기" }));
  expect(view.review).toHaveBeenCalledWith({
    project_id: "p",
    job_id: "j",
    run_id: "r",
  });
});

it("전사 성공과 연구자 검토 완료를 분리하고 일부 목록의 빈 필터를 전체 0건으로 표시하지 않는다", async () => {
  vi.mocked(api.dashboardWork).mockResolvedValue({
    ...page,
    next_cursor: "next",
    scope: { ...page.scope, enumeration_complete: false },
  });
  mount();
  await open();
  fireEvent.click(
    screen.getByRole("button", { name: "검토 완료" }),
  );
  expect(screen.getByText("불러온 범위에 해당 작업이 없습니다.")).toBeVisible();
  expect(screen.queryByText("해당 작업이 없습니다.")).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "전사 완료" }),
  );
  expect(screen.getByText("합성.wav")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "작업 더 불러오기" }),
  ).toBeEnabled();
});

it("다음 범위를 합쳐 생성 시각순으로 정렬하고 중복 응답을 하나로 유지한다", async () => {
  vi.mocked(api.dashboardWork)
    .mockResolvedValueOnce({
      ...page,
      next_cursor: "signed-next",
      scope: { ...page.scope, enumeration_complete: false },
    })
    .mockResolvedValueOnce({
      ...page,
      items: [
        row,
        {
          ...row,
          id: "p2:j2:r2",
          project_id: "p2",
          file_name: "최근.wav",
          created_at: "2026-12-03T00:00:00Z",
        },
      ],
    });
  mount();
  await open();
  fireEvent.click(screen.getByRole("button", { name: "작업 더 불러오기" }));
  await screen.findByText("최근.wav");
  expect(api.dashboardWork).toHaveBeenLastCalledWith(
    false,
    "signed-next",
    expect.any(AbortSignal),
  );
  const list = screen.getByRole("list");
  expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent(
    "최근.wav",
  );
  expect(within(list).getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByText(/목록 확인 완료/)).toBeVisible();
});

it("파일/프로젝트 검색과 업로드/결과 없는 실행의 작업 이동을 지원한다", async () => {
  vi.mocked(api.dashboardWork).mockResolvedValue({
    ...page,
    items: [
      row,
      {
        ...row,
        id: "p:j:upload",
        kind: "upload",
        run_id: null,
        mode: null,
        review: null,
        can_open_review: false,
        file_name: "대기.wav",
        status: "UPLOADING",
      },
    ],
  });
  const view = mount();
  await open();
  fireEvent.change(screen.getByLabelText("작업 검색"), {
    target: { value: "대기" },
  });
  expect(screen.queryByText("합성.wav")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "작업 보기" }));
  expect(view.jobs).toHaveBeenCalledWith("p", "j", null);
  fireEvent.change(screen.getByLabelText("작업 검색"), {
    target: { value: "과학" },
  });
  expect(screen.getByText("합성.wav")).toBeVisible();
});

it("확인 불가를 검토 완료/필요로 추정하지 않는다", async () => {
  vi.mocked(api.dashboardWork).mockResolvedValue({
    ...page,
    items: [
      {
        ...row,
        can_open_review: false,
        review: {
          state: "UNAVAILABLE",
          total_segments: null,
          reviewed_segments: null,
          reason: "SOURCE_UNAVAILABLE",
        },
      },
    ],
  });
  mount();
  await open();
  expect(screen.getByText(/확인 불가 1건/)).toBeVisible();
  fireEvent.click(
    screen.getByRole("button", { name: "검토 필요" }),
  );
  expect(screen.getByText("해당 작업이 없습니다.")).toBeVisible();
  expect(screen.queryByText("검토 0/0개 발화")).not.toBeInTheDocument();
});

it("오래된 페이지/권한 오류는 이전 목록을 버리고 수동 새로고침을 요구한다", async () => {
  vi.mocked(api.dashboardWork)
    .mockResolvedValueOnce({
      ...page,
      next_cursor: "old",
      scope: { ...page.scope, enumeration_complete: false },
    })
    .mockRejectedValueOnce(new ApiError("접근 범위가 바뀌었습니다.", 409));
  mount();
  await open();
  fireEvent.click(screen.getByRole("button", { name: "작업 더 불러오기" }));
  await screen.findByRole("alert");
  expect(screen.queryByText("합성.wav")).not.toBeInTheDocument();
  expect(api.dashboardWork).toHaveBeenCalledTimes(2);
  vi.mocked(api.dashboardWork).mockResolvedValue(page);
  fireEvent.click(screen.getByRole("button", { name: "목록 새로고침" }));
  await screen.findByText("합성.wav");
  expect(api.dashboardWork).toHaveBeenLastCalledWith(
    false,
    "",
    expect.any(AbortSignal),
  );
});

it("네트워크 오류는 자동 재시도하지 않고 같은 커서로 다시 불러올 수 있다", async () => {
  vi.mocked(api.dashboardWork)
    .mockResolvedValueOnce({
      ...page,
      next_cursor: "same",
      scope: { ...page.scope, enumeration_complete: false },
    })
    .mockRejectedValueOnce(new Error("연결 실패"));
  mount();
  await open();
  fireEvent.click(screen.getByRole("button", { name: "작업 더 불러오기" }));
  await screen.findByRole("alert");
  expect(api.dashboardWork).toHaveBeenCalledTimes(2);
  vi.mocked(api.dashboardWork).mockResolvedValue(page);
  fireEvent.click(screen.getByRole("button", { name: "작업 더 불러오기" }));
  await waitFor(() => expect(api.dashboardWork).toHaveBeenCalledTimes(3));
  expect(api.dashboardWork).toHaveBeenLastCalledWith(
    false,
    "same",
    expect.any(AbortSignal),
  );
});

it("언마운트는 관측을 중지하고 뒤늦은 응답을 표시하지 않는다", async () => {
  let done!: (data: WorkPage) => void;
  vi.mocked(api.dashboardWork).mockImplementation(
    () =>
      new Promise((resolve) => {
        done = resolve;
      }),
  );
  const view = mount();
  fireEvent.click(screen.getByRole("button", { name: "작업 모아보기" }));
  const signal = vi.mocked(api.dashboardWork).mock.calls[0][2];
  view.unmount();
  expect(signal?.aborted).toBe(true);
  await act(async () => done(page));
  expect(view.review).not.toHaveBeenCalled();
});

it("화면 행 수를 제한하고 보관 범위를 별도 조회한다", async () => {
  vi.mocked(api.dashboardWork).mockResolvedValue({
    ...page,
    scope: { ...page.scope, archived: true },
    items: Array.from({ length: 12 }, (_, i) => ({
      ...row,
      id: `r${i}`,
      file_name: `합성${i}.wav`,
    })),
  });
  render(
    <WorkDashboard archived onOpenReview={vi.fn()} onOpenJobs={vi.fn()} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "작업 모아보기" }));
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(10));
  expect(screen.getAllByRole("listitem")).toHaveLength(10);
  fireEvent.click(screen.getByRole("button", { name: "다음 10개 표시" }));
  expect(screen.getAllByRole("listitem")).toHaveLength(12);
  expect(api.dashboardWork).toHaveBeenCalledWith(
    true,
    "",
    expect.any(AbortSignal),
  );
});
