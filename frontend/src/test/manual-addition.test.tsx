import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import TranscriptEditor from "../components/TranscriptEditor";
import { api, ApiError } from "../services/api";
import { manualAdditionKey } from "../services/manual-addition";
import type { Transcript, Segment, StructureResult } from "../types";

vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/api")>();
  return {
    ApiError: actual.ApiError,
    api: {
      insertSegment: vi.fn(),
      undoStructure: vi.fn(),
      redoStructure: vi.fn(),
      audioCoverage: vi.fn(),
      runHistory: vi.fn(),
      originalAudio: vi.fn(),
      waveform: vi.fn(),
      downloadRun: vi.fn(),
      saveRunSegment: vi.fn(),
    },
  };
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const first: Segment = {
  id: "s1",
  text: "원래 발화",
  original_text: "원래 발화",
  speaker: "A",
  start_ms: 0,
  end_ms: 1000,
  revision: 1,
  status: "NEEDS_REVIEW",
  reviewed_by: null,
  reasons: [],
  agreement: "SINGLE_PROVIDER",
  candidates: [{ provider: "Cloudflare", text: "원래 발화" }],
};
const data: Transcript = {
  id: "r",
  title: "합성",
  mode: "live",
  writable: true,
  structure_revision: 0,
  edits: [],
  segments: [first],
  audio: { format: "wav", duration_seconds: 3, size_bytes: 4 },
  source: {
    provider: "cloudflare",
    model: "test",
    source_sha256: "audio",
    result_sha256: "result",
  },
};
const manual: Segment = {
  ...first,
  id: "manual",
  text: "  추가 발화  ",
  original_text: "",
  speaker: "추가 화자",
  start_ms: 1200,
  end_ms: 2200,
  agreement: "HUMAN_ADDED",
  manually_added: true,
  source_segment_ids: [],
  candidates: [],
};
const added: StructureResult = {
  operation_id: "insert",
  selected_segment_id: "manual",
  transcript: {
    ...data,
    structure_revision: 1,
    segments: [first, manual],
    structure_undo: {
      event_id: "insert",
      operation: "INSERT",
      can_undo: true,
      blocked_reason: "",
      current_segments: [manual],
      restored_segments: [],
    },
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.mocked(api.waveform).mockResolvedValue({
    version: 1,
    source_sha256: "audio",
    duration_seconds: 3,
    peaks: [0],
  });
  vi.mocked(api.insertSegment).mockResolvedValue(added);
  vi.mocked(api.undoStructure).mockResolvedValue({
    operation_id: "undo",
    selected_segment_id: "s1",
    transcript: {
      ...data,
      structure_revision: 2,
      structure_redo: {
        event_id: "undo",
        operation: "INSERT",
        can_redo: true,
        blocked_reason: "",
        current_segments: [],
        restored_segments: [manual],
      },
    },
  });
  vi.mocked(api.redoStructure).mockResolvedValue({
    ...added,
    transcript: { ...added.transcript, structure_revision: 3 },
  });
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
  vi.mocked(api.audioCoverage).mockResolvedValue({
    version: 1,
    method: "rms_sound_intervals",
    source_sha256: "audio",
    result_sha256: "result",
    threshold_db: -35,
    window_ms: 20,
    minimum_silence_ms: 400,
    minimum_gap_ms: 300,
    duration_ms: 3000,
    structure_revision: 0,
    segment_revisions: { s1: 1 },
    sound_interval_count: 1,
    unknown_time_count: 0,
    empty_text_count: 0,
    candidate_count: 1,
    candidate_duration_ms: 1000,
    candidates: [{ start_ms: 1200, end_ms: 2200 }],
    truncated: false,
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
function Harness({
  source = data,
  reload,
}: {
  source?: Transcript;
  reload?: () => Promise<void>;
}) {
  const [transcript, setTranscript] = useState(source);
  return (
    <TranscriptEditor
      transcript={transcript}
      setTranscript={setTranscript}
      context={context}
      draftScope="manual-test"
      onClose={() => {}}
      onReload={reload}
    />
  );
}
function open(source = data, reload?: () => Promise<void>) {
  const view = render(<Harness source={source} reload={reload} />);
  fireEvent.click(screen.getByText("음성 공백 확인"));
  return view;
}
function fill() {
  fireEvent.change(screen.getByLabelText("추가 발화"), {
    target: { value: "  추가 발화  " },
  });
  fireEvent.change(screen.getByLabelText("추가 화자"), {
    target: { value: "추가 화자" },
  });
  fireEvent.change(screen.getByLabelText("추가 시작(초)"), {
    target: { value: "1.2" },
  });
  fireEvent.change(screen.getByLabelText("추가 종료(초)"), {
    target: { value: "2.2" },
  });
}

it("공백 후보의 시각으로 추가 폼을 열고 원문과 구분해 저장·내보내기·되돌리기/다시 실행한다", async () => {
  open();
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "0:01.2–0:02.2 발화 추가" }),
  );
  expect(screen.getByLabelText("추가 시작(초)")).toHaveValue(1.2);
  fill();
  fireEvent.click(screen.getByRole("button", { name: "발화 추가 저장" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(manual.text),
  );
  expect(api.insertSegment).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      text: manual.text,
      start_ms: 1200,
      end_ms: 2200,
      segment_revisions: { s1: 1 },
      structure_revision: 0,
    }),
  );
  expect(
    screen.getByRole("heading", { name: "연구자 직접 추가" }),
  ).toBeInTheDocument();
  expect(localStorage.getItem(manualAdditionKey("manual-test"))).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "JSON" }));
  await waitFor(() =>
    expect(api.downloadRun).toHaveBeenCalledWith(context, "json"),
  );
  fireEvent.click(screen.getByText("발화 추가 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "추가한 발화 되돌리기" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(first.text),
  );
  fireEvent.click(screen.getByText("발화 추가 다시 실행"));
  fireEvent.click(
    screen.getByRole("button", { name: "추가한 발화 다시 실행" }),
  );
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(manual.text),
  );
});

it("후보가 없어도 직접 시각을 지정하고 기본 입력 검증을 통과해야 저장한다", () => {
  open();
  fireEvent.click(screen.getByRole("button", { name: "발화 직접 추가" }));
  const save = screen.getByRole("button", { name: "발화 추가 저장" });
  expect(save).toBeDisabled();
  fill();
  expect(save).toBeEnabled();
  fireEvent.change(screen.getByLabelText("추가 시작(초)"), {
    target: { value: "0.5" },
  });
  expect(screen.getByText("기존 발화와 시각이 겹칩니다.")).toBeInTheDocument();
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("추가 시작(초)"), {
    target: { value: "1.2" },
  });
  fireEvent.change(screen.getByLabelText("추가 종료(초)"), {
    target: { value: "4" },
  });
  expect(save).toBeDisabled();
  expect(api.insertSegment).not.toHaveBeenCalled();
});

it("닫기/재열기에도 추가 초안을 보관하고 다른 후보로 덮어쓰지 않는다", async () => {
  const view = open();
  fireEvent.click(screen.getByRole("button", { name: "발화 직접 추가" }));
  fill();
  fireEvent.click(screen.getByRole("button", { name: "발화 직접 추가" }));
  expect(screen.getByText(/작성 중인 추가 발화/)).toBeInTheDocument();
  view.unmount();
  open();
  expect(screen.getByLabelText("추가 발화")).toHaveValue(manual.text);
  fireEvent.click(screen.getByRole("button", { name: "추가 초안 지우기" }));
  expect(screen.queryByLabelText("추가 발화")).not.toBeInTheDocument();
});

it("실패 후 UUID를 유지해 재시도하고 처리 중 중복 저장을 차단한다", async () => {
  let reject!: (e: Error) => void;
  vi.mocked(api.insertSegment).mockImplementationOnce(
    () =>
      new Promise((_yes, no) => {
        reject = no;
      }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "발화 직접 추가" }));
  fill();
  fireEvent.click(screen.getByRole("button", { name: "발화 추가 저장" }));
  expect(screen.getByRole("button", { name: "추가 저장 중…" })).toBeDisabled();
  await act(async () => reject(new Error("연결 오류")));
  await screen.findByText("연결 오류");
  fireEvent.click(screen.getByRole("button", { name: "발화 추가 저장" }));
  await waitFor(() => expect(api.insertSegment).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.insertSegment).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.insertSegment).mock.calls[1][1].request_id,
  );
});

it("다른 창 저장과 기존 활성 발화 초안을 보호한다", async () => {
  const view = open();
  fireEvent.click(screen.getByRole("button", { name: "발화 직접 추가" }));
  fill();
  view.unmount();
  open({
    ...data,
    structure_revision: 1,
    segments: [{ ...first, revision: 2 }],
  });
  expect(
    screen.getByText("저장본이 바뀌었습니다. 추가 초안은 보관했습니다."),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "발화 추가 저장" })).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "최신 저장본으로 시각 확인" }),
  );
  localStorage.setItem(
    "sciencetalk-v2-manual-test-s1",
    JSON.stringify({ ...first, text: "다른 초안" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "발화 추가 저장" }));
  await screen.findByText(
    "저장하지 않은 초안이 있습니다. 저장 후 발화를 추가하세요.",
  );
  expect(api.insertSegment).not.toHaveBeenCalled();
});

it("409에서는 저장본을 다시 읽고 추가 입력을 유지한다", async () => {
  const reload = vi.fn(async () => {});
  vi.mocked(api.insertSegment).mockRejectedValueOnce(
    new ApiError("시각 충돌", 409),
  );
  open(data, reload);
  fireEvent.click(screen.getByRole("button", { name: "발화 직접 추가" }));
  fill();
  fireEvent.click(screen.getByRole("button", { name: "발화 추가 저장" }));
  await screen.findByText("시각 충돌");
  expect(reload).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("추가 발화")).toHaveValue(manual.text);
  expect(localStorage.getItem(manualAdditionKey("manual-test"))).toContain(
    manual.text,
  );
});

it("읽기 전용에서는 추가 버튼이 없고 단축키로도 저장하지 않는다", () => {
  open({ ...data, writable: false });
  expect(
    screen.queryByRole("button", { name: "발화 직접 추가" }),
  ).not.toBeInTheDocument();
  fireEvent.keyDown(screen.getByRole("heading", { name: "전사 검토" }), {
    key: "z",
    ctrlKey: true,
  });
  expect(api.insertSegment).not.toHaveBeenCalled();
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it("원래 발화가 없어도 직접 추가 저장을 실행할 수 있다", async () => {
  open({ ...data, segments: [] });
  fireEvent.click(screen.getByRole("button", { name: "발화 직접 추가" }));
  fill();
  fireEvent.click(screen.getByRole("button", { name: "발화 추가 저장" }));
  await waitFor(() =>
    expect(api.insertSegment).toHaveBeenCalledWith(
      context,
      expect.objectContaining({ segment_revisions: {} }),
    ),
  );
});
