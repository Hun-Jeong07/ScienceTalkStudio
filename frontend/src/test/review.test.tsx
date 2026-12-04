import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RunReview from "../features/uploads/RunReview";
import { api, ApiError } from "../services/api";
import type { ReviewContext, Segment, Transcript } from "../types";

vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/api")>();
  return {
    ApiError: actual.ApiError,
    api: {
      runTranscript: vi.fn(),
      saveRunSegment: vi.fn(),
      runHistory: vi.fn(),
      downloadRun: vi.fn(),
    },
  };
});
const context: ReviewContext = { project_id: "p1", job_id: "j1", run_id: "r1" };
const segment: Segment = {
  id: "c0:s1",
  start_ms: 0,
  end_ms: 1000,
  timestamp_source: "provider",
  text: "어, 3 kg이 아니야.",
  original_text: "어, 3 kg이 아니야.",
  speaker: "화자 미지정",
  candidates: [{ provider: "Cloudflare Whisper", text: "어, 3 kg이 아니야." }],
  agreement: "SINGLE_PROVIDER",
  status: "NEEDS_REVIEW",
  revision: 1,
  reviewed_by: null,
  reasons: [],
};
const transcript: Transcript = {
  id: "r1",
  mode: "live",
  title: "synthetic.wav",
  ...context,
  writable: true,
  segments: [segment],
  edits: [],
};
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  window.history.replaceState(null, "", "/");
  vi.mocked(api.runTranscript).mockResolvedValue(transcript);
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
  vi.mocked(api.saveRunSegment).mockImplementation(
    async (_context, _id, draft) => ({
      ...segment,
      ...draft,
      revision: draft.revision + 1,
    }),
  );
  vi.mocked(api.downloadRun).mockResolvedValue(undefined);
});
const open = (scope = context) =>
  render(
    <RunReview
      context={scope}
      uid="u1"
      authMode="firebase"
      onClose={() => {}}
    />,
  );

describe("실제 전사 편집과 내보내기", () => {
  it("프로젝트의 모의 결과도 합성 표시를 유지해 저장하고 내보낸다", async () => {
    vi.mocked(api.runTranscript).mockResolvedValue({
      ...transcript,
      mode: "mock",
    });
    open();
    expect(
      await screen.findByText(
        "합성 전사문 · 실제 음성 인식 결과 아님 · 시각은 모의 구간",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("체험 전사문")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "합성 수정문" },
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(api.saveRunSegment).toHaveBeenCalledWith(
        context,
        segment.id,
        expect.objectContaining({ text: "합성 수정문" }),
        expect.any(String),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "JSON" }));
    await waitFor(() => expect(api.downloadRun).toHaveBeenCalled());
    expect(
      screen.queryByText(
        "Cloudflare 실제 전사 · 단일 제공자 · 연구자 검토 필요",
      ),
    ).not.toBeInTheDocument();
  });
  it("다운로드가 준비되면 다시 받을 수 있는 링크를 제공하고 닫을 때 해제한다", async () => {
    const previous = URL.revokeObjectURL;
    const revoke = vi.fn();
    URL.revokeObjectURL = revoke;
    vi.mocked(api.downloadRun).mockResolvedValue({
      url: "blob:review-test",
      filename: "review.txt",
    });
    try {
      const view = open();
      await screen.findByLabelText("전사문");
      fireEvent.click(screen.getByRole("button", { name: "TXT" }));
      const link = await screen.findByRole("link", { name: "TXT 파일 받기" });
      expect(link).toHaveAttribute("href", "blob:review-test");
      expect(link).toHaveAttribute("download", "review.txt");
      view.unmount();
      expect(revoke).toHaveBeenCalledWith("blob:review-test");
    } finally {
      URL.revokeObjectURL = previous;
    }
  });
  it("여러 구간 저장 응답의 순서가 바뀌어도 최신 수정본을 유지한다", async () => {
    const second = {
      ...segment,
      id: "c0:s2",
      text: "두 번째 원문",
      original_text: "두 번째 원문",
    };
    vi.mocked(api.runTranscript).mockResolvedValue({
      ...transcript,
      segments: [segment, second],
    });
    const resolve: Record<string, (value: Segment) => void> = {};
    vi.mocked(api.saveRunSegment).mockImplementation(
      (_ctx, id) =>
        new Promise<Segment>((done) => {
          resolve[id] = done;
        }),
    );
    open();
    await screen.findByLabelText("전사문");
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "첫 저장" },
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    fireEvent.click(screen.getByRole("button", { name: /두 번째 원문/ }));
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "둘째 저장" },
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await act(async () => {
      resolve[second.id]({ ...second, text: "둘째 저장", revision: 2 });
    });
    await act(async () => {
      resolve[segment.id]({ ...segment, text: "첫 저장", revision: 2 });
    });
    expect(screen.getByText("첫 저장")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /둘째 저장/ }),
    ).toBeInTheDocument();
  });
  it("실제 원문을 열고 단일 제공자를 합의로 표시하지 않는다", async () => {
    open();
    expect(
      await screen.findByText(
        "Cloudflare 실제 전사 · 단일 제공자 · 연구자 검토 필요",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("전사문")).toHaveValue(segment.text);
    expect(screen.queryByText("AI 합의")).not.toBeInTheDocument();
    expect(
      screen.queryByText("합성 전사문 · 원본 음성 없음"),
    ).not.toBeInTheDocument();
    expect(api.runHistory).not.toHaveBeenCalled();
  });
  it("실제 실행 범위에 수정·화자·확인 상태를 저장한다", async () => {
    open();
    await screen.findByLabelText("전사문");
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "  어, 아니야. 3 kg · 5 m/s.  " },
    });
    fireEvent.change(screen.getByLabelText("화자"), {
      target: { value: "화자 A" },
    });
    fireEvent.click(screen.getByRole("button", { name: "확인 완료" }));
    expect(await screen.findByText("저장됨")).toBeInTheDocument();
    expect(api.saveRunSegment).toHaveBeenCalledWith(
      context,
      segment.id,
      {
        text: "  어, 아니야. 3 kg · 5 m/s.  ",
        speaker: "화자 A",
        status: "REVIEWED",
        revision: 1,
      },
      expect.any(String),
    );
    expect(
      localStorage.getItem("sciencetalk-v2-firebase-u1-p1-j1-r1-c0:s1"),
    ).toBeNull();
  });
  it("미저장 초안을 차단하고 저장 후 세 형식으로 내보낸다", async () => {
    open();
    await screen.findByLabelText("전사문");
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "수정한 합성 발화" },
    });
    fireEvent.click(screen.getByRole("button", { name: "TXT" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "저장하지 않은 초안",
    );
    expect(api.downloadRun).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await screen.findByText("저장됨");
    for (const format of ["txt", "csv", "json"] as const) {
      fireEvent.click(
        screen.getByRole("button", { name: format.toUpperCase() }),
      );
      await waitFor(() =>
        expect(api.downloadRun).toHaveBeenCalledWith(context, format),
      );
    }
  });
  it("저장 충돌이면 초안을 유지하고 최신 저장본 확인 후에만 재저장한다", async () => {
    vi.mocked(api.saveRunSegment).mockRejectedValueOnce(
      new ApiError("다른 창에서 수정됨", 409),
    );
    open();
    await screen.findByLabelText("전사문");
    vi.mocked(api.runTranscript).mockResolvedValue({
      ...transcript,
      segments: [{ ...segment, text: "다른 창의 저장본", revision: 2 }],
    });
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "보존할 내 초안" },
    });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    expect(
      await screen.findByText("저장본이 바뀌었습니다. 초안을 유지했습니다."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("전사문")).toHaveValue("보존할 내 초안");
    expect(screen.getByRole("button", { name: "저장" })).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", {
        name: "최신 저장본 확인 · 내 초안으로 검토",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await screen.findByText("저장됨");
    expect(vi.mocked(api.saveRunSegment).mock.calls[1][2].revision).toBe(2);
  });
  it("다른 실행의 같은 구간 ID에 초안이 섞이지 않는다", async () => {
    const view = open();
    await screen.findByLabelText("전사문");
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "첫 실행 초안" },
    });
    view.unmount();
    open({ ...context, run_id: "r2" });
    expect(await screen.findByLabelText("전사문")).toHaveValue(segment.text);
  });
  it("공유 사용자는 읽기와 내보내기만 가능하고 이력을 따로 읽는다", async () => {
    vi.mocked(api.runTranscript).mockResolvedValue({
      ...transcript,
      writable: false,
    });
    vi.mocked(api.runHistory).mockResolvedValue({
      items: [
        {
          id: "e1",
          segment_id: segment.id,
          editor_uid: "u1",
          editor_name: "연구자",
          created_at: "2026-11-25T01:00:00Z",
          before: segment,
          after: { ...segment, text: "저장된 수정", revision: 2 },
        },
      ],
      next_offset: null,
    });
    open();
    await screen.findByLabelText("전사문");
    expect(screen.getByLabelText("전사문")).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "저장" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("수정 이력"));
    expect(
      await screen.findByText(/이후: 화자 미지정 · 저장된 수정/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "TXT" }));
    await waitFor(() =>
      expect(api.downloadRun).toHaveBeenCalledWith(context, "txt"),
    );
  });
  it("시간 미상과 빈 전사문을 처리하며 오류를 샘플로 바꾸지 않는다", async () => {
    vi.mocked(api.runTranscript).mockResolvedValue({
      ...transcript,
      segments: [{ ...segment, start_ms: null, end_ms: null }],
    });
    const view = open();
    expect((await screen.findAllByText(/시간 미상/)).length).toBeGreaterThan(0);
    view.unmount();
    vi.mocked(api.runTranscript).mockResolvedValue({
      ...transcript,
      segments: [],
    });
    const empty = open();
    expect(
      await screen.findByText("이 조건에 해당하는 발화가 없습니다."),
    ).toBeInTheDocument();
    empty.unmount();
    vi.mocked(api.runTranscript).mockRejectedValue(new Error("원본 결과 없음"));
    open();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "원본 결과 없음",
    );
    expect(screen.queryByLabelText("전사문")).not.toBeInTheDocument();
  });
});

it("입력이 멈춘 뒤 최신 초안을 한 번 자동 저장하고 revision을 반영한다", async () => {
  open();
  const input = await screen.findByLabelText("전사문");
  vi.useFakeTimers();
  try {
    fireEvent.change(input, { target: { value: "수정 중" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(800);
    });
    expect(api.saveRunSegment).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "최종 초안" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1201);
    });
    expect(api.saveRunSegment).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.saveRunSegment).mock.calls[0][2].text).toBe(
      "최종 초안",
    );
    expect(screen.getByText("저장됨")).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(api.saveRunSegment).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
  }
});
it("자동 저장 실패는 초안을 남기고 재시도 폭주 없이 같은 요청 ID로 수동 재시도한다", async () => {
  open();
  const input = await screen.findByLabelText("전사문");
  vi.mocked(api.saveRunSegment).mockRejectedValueOnce(
    new Error("네트워크 오류"),
  );
  vi.useFakeTimers();
  try {
    fireEvent.change(input, { target: { value: "보관할 초안" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1201);
    });
    expect(screen.getByText("네트워크 오류")).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(api.saveRunSegment).toHaveBeenCalledTimes(1);
    expect(localStorage.length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(api.saveRunSegment).toHaveBeenCalledTimes(2);
    expect(vi.mocked(api.saveRunSegment).mock.calls[0][3]).toBe(
      vi.mocked(api.saveRunSegment).mock.calls[1][3],
    );
  } finally {
    vi.useRealTimers();
  }
});
it("자동 저장을 끄거나 편집기를 닫으면 대기 중 서버 쓰기를 취소한다", async () => {
  const view = open();
  const input = await screen.findByLabelText("전사문");
  vi.useFakeTimers();
  try {
    fireEvent.change(input, { target: { value: "아직 보관만" } });
    fireEvent.click(screen.getByRole("button", { name: "자동 저장 켜짐" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(api.saveRunSegment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "자동 저장 꺼짐" }));
    view.unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(api.saveRunSegment).not.toHaveBeenCalled();
    expect(localStorage.length).toBeGreaterThan(0);
  } finally {
    vi.useRealTimers();
  }
});

it("시각만 바꿔도 자동 저장하며 잘못된 범위는 초안으로 보관한다", async () => {
  open();
  await screen.findByLabelText("전사문");
  vi.useFakeTimers();
  try {
    fireEvent.change(screen.getByLabelText("시작(초)"), {
      target: { value: "2" },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(api.saveRunSegment).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("시작");
    fireEvent.change(screen.getByLabelText("시작(초)"), {
      target: { value: "0.1" },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1201);
    });
    expect(vi.mocked(api.saveRunSegment).mock.calls[0][2].timing).toEqual({
      start_ms: 100,
      end_ms: 1000,
    });
  } finally {
    vi.useRealTimers();
  }
});
it("시간 초안이 있으면 내보내기를 막고 읽기 전용에서는 시각을 바꿀 수 없다", async () => {
  const view = open();
  await screen.findByLabelText("전사문");
  fireEvent.click(screen.getByRole("button", { name: "자동 저장 켜짐" }));
  fireEvent.change(screen.getByLabelText("시작(초)"), {
    target: { value: "0.1" },
  });
  fireEvent.click(screen.getByRole("button", { name: "CSV" }));
  await screen.findByText("저장하지 않은 초안이 있습니다. 저장 후 내보내세요.");
  expect(api.downloadRun).not.toHaveBeenCalled();
  view.unmount();
  vi.mocked(api.runTranscript).mockResolvedValue({
    ...transcript,
    writable: false,
  });
  open();
  expect(await screen.findByLabelText("시작(초)")).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "자동 저장 켜짐" }),
  ).not.toBeInTheDocument();
});

it("닫힌 편집기의 늦은 저장 응답이 다시 작성한 새 초안을 지우지 않는다", async () => {
  const first = open();
  await screen.findByLabelText("전사문");
  let resolve!: (value: Segment) => void;
  vi.mocked(api.saveRunSegment).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  vi.useFakeTimers();
  let second: ReturnType<typeof open> | undefined;
  try {
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "먼저 저장" },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1201);
    });
    expect(api.saveRunSegment).toHaveBeenCalledTimes(1);
    first.unmount();
    second = open();
    await act(async () => {
      await Promise.resolve();
    });
    fireEvent.change(screen.getByLabelText("전사문"), {
      target: { value: "새로 작성한 초안" },
    });
    await act(async () =>
      resolve({ ...segment, text: "먼저 저장", revision: 2 }),
    );
    const key = localStorage.key(0)!;
    expect(JSON.parse(localStorage.getItem(key)!).text).toBe(
      "새로 작성한 초안",
    );
  } finally {
    second?.unmount();
    vi.useRealTimers();
  }
});
