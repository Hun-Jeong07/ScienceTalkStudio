import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import StudyTimingPanel from "../components/StudyTimingPanel";
import { api } from "../services/api";
import {
  timingContext as context,
  timingSession as row,
  timingPage as page,
} from "./study-timing-fixture";
import { timingCSV, timingJSON } from "../services/study-timing-export";
vi.mock("../services/api", () => ({
  api: {
    studyTimings: vi.fn(),
    ownTiming: vi.fn(),
    startTiming: vi.fn(),
    changeTiming: vi.fn(),
    pauseOwnTiming: vi.fn(),
    timingHistory: vi.fn(),
  },
}));
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.studyTimings).mockResolvedValue(page);
  vi.mocked(api.startTiming).mockResolvedValue(row);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});
async function load() {
  fireEvent.click(screen.getByText("검토 시간 기록"));
  fireEvent.click(screen.getByRole("button", { name: "측정 기록 불러오기" }));
  await screen.findByRole("button", { name: "시간 측정 시작" });
}
it("열기만으로 조회나 측정을 시작하지 않는다", async () => {
  render(<StudyTimingPanel context={context} />);
  fireEvent.click(screen.getByText("검토 시간 기록"));
  expect(api.studyTimings).not.toHaveBeenCalled();
  expect(api.startTiming).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "측정 기록 불러오기" }));
  await screen.findByText("저장된 측정이 없습니다.");
  expect(screen.getByRole("option", { name: "Google 단독" })).toBeDisabled();
  expect(api.changeTiming).not.toHaveBeenCalled();
});
it("명시적 시작 뒤 30초 확인을 저장하고 일시정지하면 주기 확인을 멈춘다", async () => {
  const harness = render(<StudyTimingPanel context={context} />);
  await load();
  vi.useFakeTimers();
  try {
    vi.mocked(api.changeTiming)
      .mockResolvedValueOnce({ ...row, revision: 2, active_ms: 30000 })
      .mockResolvedValueOnce({
        ...row,
        revision: 3,
        state: "PAUSED",
        active_ms: 45000,
      });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "시간 측정 시작" }));
    });
    expect(api.startTiming).toHaveBeenCalledWith(
      context,
      expect.objectContaining({
        condition: "assisted_review",
        request_id: expect.any(String),
      }),
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(api.changeTiming).toHaveBeenCalledWith(
      context,
      row.id,
      expect.objectContaining({ action: "heartbeat", expected_revision: 1 }),
    );
    expect(
      screen.getByRole("region", { name: "현재 시간 측정" }),
    ).toHaveTextContent("00:00:30");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "측정 일시정지" }));
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(90000);
    });
    expect(api.changeTiming).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("button", { name: "이 측정 재개" })).toBeEnabled();
  } finally {
    harness.unmount();
    vi.useRealTimers();
  }
});
it("연결 실패는 자동 재시도하지 않고 같은 시작 요청 ID를 유지한다", async () => {
  vi.mocked(api.startTiming)
    .mockRejectedValueOnce(new Error("연결 끊김"))
    .mockResolvedValue(row);
  render(<StudyTimingPanel context={context} />);
  await load();
  fireEvent.click(screen.getByRole("button", { name: "시간 측정 시작" }));
  await screen.findByText("연결 끊김");
  fireEvent.click(screen.getByRole("button", { name: "시간 측정 시작" }));
  await screen.findByRole("region", { name: "현재 시간 측정" });
  expect(vi.mocked(api.startTiming).mock.calls[0]).toEqual(
    vi.mocked(api.startTiming).mock.calls[1],
  );
});
it("화면을 다시 열어 불러온 진행 기록은 확인 버튼 전까지 자동으로 시간을 쓰지 않는다", async () => {
  vi.mocked(api.studyTimings).mockResolvedValue({
    ...page,
    items: [row],
    own_active: row,
  });
  const harness = render(<StudyTimingPanel context={context} />);
  await load();
  vi.useFakeTimers();
  try {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(120000);
    });
    expect(api.changeTiming).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: "측정 상태 확인·이어가기" }),
    ).toBeEnabled();
  } finally {
    harness.unmount();
    vi.useRealTimers();
  }
});
it("주기 확인 오류와 숨겨진 탭에서는 자동 확인을 멈춘다", async () => {
  const harness = render(<StudyTimingPanel context={context} />);
  await load();
  vi.useFakeTimers();
  try {
    vi.mocked(api.changeTiming).mockRejectedValue(new Error("확인 실패"));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "시간 측정 시작" }));
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("확인 실패");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(90000);
    });
    expect(api.changeTiming).toHaveBeenCalledTimes(1);
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    fireEvent(document, new Event("visibilitychange"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(90000);
    });
    expect(api.changeTiming).toHaveBeenCalledTimes(1);
  } finally {
    harness.unmount();
    vi.useRealTimers();
  }
});
it("다른 녹음의 자기 측정은 새 측정 전 일시정지할 수 있다", async () => {
  const other = { ...row, run_id: "other-run" };
  vi.mocked(api.studyTimings).mockResolvedValue({ ...page, own_active: other });
  vi.mocked(api.pauseOwnTiming).mockResolvedValue({
    ...other,
    state: "PAUSED",
    revision: 2,
  });
  render(<StudyTimingPanel context={context} />);
  await load();
  expect(screen.getByRole("button", { name: "시간 측정 시작" })).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "진행 중 측정 일시정지" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "시간 측정 시작" }),
    ).toBeEnabled(),
  );
  expect(api.pauseOwnTiming).toHaveBeenCalledWith(
    expect.objectContaining({
      run_id: "other-run",
      session_id: row.id,
      expected_revision: 1,
    }),
  );
});
it("잘못된 측정은 이유가 있어야 제외하며 이력도 명시적으로 불러온다", async () => {
  vi.mocked(api.studyTimings).mockResolvedValue({
    ...page,
    items: [{ ...row, state: "COMPLETED", active_ms: 30000 }],
  });
  vi.mocked(api.changeTiming).mockResolvedValue({
    ...row,
    state: "EXCLUDED",
    revision: 2,
    active_ms: 30000,
  });
  vi.mocked(api.timingHistory).mockResolvedValue({
    items: [
      {
        id: "e",
        action: "finish",
        actor_uid: "owner",
        created_at: row.updated_at,
        before_revision: 1,
        after_revision: 2,
        credited_ms: 30000,
        excluded_gap_ms: 0,
        reason: "",
      },
    ],
    next_cursor: null,
  });
  render(<StudyTimingPanel context={context} />);
  await load();
  expect(screen.getByRole("button", { name: "측정에서 제외" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("측정 제외·복원 이유"), {
    target: { value: "조건을 잘못 선택함" },
  });
  fireEvent.click(screen.getByRole("button", { name: "측정에서 제외" }));
  await screen.findByRole("button", { name: "측정 포함 복원" });
  expect(api.changeTiming).toHaveBeenCalledWith(
    context,
    row.id,
    expect.objectContaining({
      action: "exclude",
      reason: "조건을 잘못 선택함",
    }),
  );
  expect(api.timingHistory).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "측정 이력" }));
  await screen.findByRole("region", { name: "시간 측정 이력" });
});
it("읽기 공유는 측정을 바꾸지 않고 내보내기는 불러온 범위와 출처를 보존한다", async () => {
  vi.mocked(api.studyTimings).mockResolvedValue({
    ...page,
    can_manage: false,
    can_measure: false,
    items: [row],
    next_cursor: "next",
  });
  render(<StudyTimingPanel context={context} />);
  fireEvent.click(screen.getByText("검토 시간 기록"));
  fireEvent.click(screen.getByRole("button", { name: "측정 기록 불러오기" }));
  await screen.findByText(/내보내기는 화면에 불러온 기록 기준/);
  expect(screen.queryByRole("button", { name: "시간 측정 시작" })).toBeNull();
  expect(screen.queryByRole("button", { name: "측정에서 제외" })).toBeNull();
  const before = JSON.stringify(row);
  const exported = JSON.parse(timingJSON(context, [row], true));
  expect(exported.has_more_records).toBe(true);
  expect(exported.items[0].reference).toEqual(row.reference);
  const csv = timingCSV(
    [{ ...row, owner_name: "=SUM(1,1)", last_reason: '줄\n"따옴표"' }],
    true,
  );
  expect(csv).toContain("has_more_records");
  expect(csv).toContain("records_loaded_in_this_view");
  expect(csv).toContain('"true"');
  expect(csv).toContain("'=SUM(1,1)");
  expect(csv).toContain('""따옴표""');
  expect(JSON.stringify(row)).toBe(before);
});

it("생성 권한이 낮아져도 현재 녹음의 자기 측정은 안전한 정리 경로로 멈춘다", async () => {
  vi.mocked(api.studyTimings).mockResolvedValue({
    ...page,
    can_manage: false,
    can_measure: false,
    items: [row],
    own_active: row,
  });
  vi.mocked(api.pauseOwnTiming).mockResolvedValue({
    ...row,
    state: "PAUSED",
    revision: 2,
  });
  render(<StudyTimingPanel context={context} />);
  fireEvent.click(screen.getByText("검토 시간 기록"));
  fireEvent.click(screen.getByRole("button", { name: "측정 기록 불러오기" }));
  await screen.findByRole("region", { name: "현재 시간 측정" });
  expect(
    screen.getByRole("button", { name: "측정 상태 확인·이어가기" }),
  ).toBeDisabled();
  expect(screen.getByRole("button", { name: "측정 종료" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "측정 일시정지" }));
  await waitFor(() =>
    expect(screen.queryByRole("region", { name: "현재 시간 측정" })).toBeNull(),
  );
  expect(api.pauseOwnTiming).toHaveBeenCalledWith(
    expect.objectContaining({
      session_id: row.id,
      run_id: context.run_id,
      expected_revision: 1,
    }),
  );
  expect(api.changeTiming).not.toHaveBeenCalled();
});

it("프로젝트 목록 접근을 잃어도 원문 참조 없는 자기 진행 정보로 측정을 멈춘다", async () => {
  vi.mocked(api.studyTimings).mockRejectedValue(
    new Error("프로젝트 접근 없음"),
  );
  const { reference, owner_name, last_reason, ...safe } = row;
  vi.mocked(api.ownTiming).mockResolvedValue({ active: safe });
  vi.mocked(api.pauseOwnTiming).mockResolvedValue({
    ...safe,
    state: "PAUSED",
    revision: 2,
  });
  render(<StudyTimingPanel context={context} />);
  fireEvent.click(screen.getByText("검토 시간 기록"));
  fireEvent.click(screen.getByRole("button", { name: "측정 기록 불러오기" }));
  await screen.findByText(
    "이 녹음의 기록은 조회할 수 없습니다. 진행 중인 내 측정만 멈출 수 있습니다.",
  );
  expect(api.ownTiming).toHaveBeenCalledWith(expect.any(AbortSignal));
  expect(screen.queryByRole("button", { name: "시간 측정 시작" })).toBeNull();
  expect(screen.queryByText("저장된 측정이 없습니다.")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "측정 일시정지" }));
  await waitFor(() =>
    expect(screen.queryByRole("region", { name: "현재 시간 측정" })).toBeNull(),
  );
  expect(api.changeTiming).not.toHaveBeenCalled();
});
