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
import type { Segment, StructureResult, Transcript } from "../types";

vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/api")>();
  return {
    ApiError: actual.ApiError,
    api: {
      deleteSegment: vi.fn(),
      undoStructure: vi.fn(),
      redoStructure: vi.fn(),
      runHistory: vi.fn(),
      waveform: vi.fn(),
      originalAudio: vi.fn(),
      downloadRun: vi.fn(),
      saveRunSegment: vi.fn(),
    },
  };
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const manual: Segment = {
  id: "manual",
  text: "  잘못 추가한 발화  ",
  speaker: "수동 화자",
  original_text: "",
  candidates: [],
  start_ms: 1200,
  end_ms: 2200,
  revision: 4,
  status: "REVIEWED",
  reviewed_by: "u",
  agreement: "HUMAN_ADDED",
  manually_added: true,
  source_segment_ids: [],
  reasons: [],
};
const original: Segment = {
  ...manual,
  id: "asr",
  text: "원래 발화",
  original_text: "원래 발화",
  start_ms: 0,
  end_ms: 1000,
  agreement: "SINGLE_PROVIDER",
  manually_added: false,
  source_segment_ids: ["asr"],
  candidates: [{ provider: "Cloudflare", text: "원래 발화" }],
};
const source: Transcript = {
  id: "r",
  title: "합성",
  mode: "live",
  writable: true,
  structure_revision: 3,
  segments: [manual, original],
  edits: [],
  audio: { format: "wav", size_bytes: 4, duration_seconds: 3 },
};
const deleted: StructureResult = {
  operation_id: "delete",
  selected_segment_id: "asr",
  transcript: {
    ...source,
    structure_revision: 4,
    segments: [original],
    structure_undo: {
      event_id: "delete",
      operation: "DELETE",
      can_undo: true,
      blocked_reason: "",
      current_segments: [],
      restored_segments: [manual],
    },
  },
};
const restored: StructureResult = {
  operation_id: "undo",
  selected_segment_id: "manual",
  transcript: {
    ...source,
    structure_revision: 5,
    segments: [{ ...manual, revision: 6 }, original],
    structure_redo: {
      event_id: "undo",
      operation: "DELETE",
      can_redo: true,
      blocked_reason: "",
      current_segments: [{ ...manual, revision: 6 }],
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
  vi.mocked(api.deleteSegment).mockResolvedValue(deleted);
  vi.mocked(api.undoStructure).mockResolvedValue(restored);
  vi.mocked(api.redoStructure).mockResolvedValue({
    ...deleted,
    transcript: { ...deleted.transcript, structure_revision: 6 },
  });
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
function Harness({
  data = source,
  reload,
}: {
  data?: Transcript;
  reload?: () => Promise<void>;
}) {
  const [transcript, setTranscript] = useState(data);
  return (
    <TranscriptEditor
      transcript={transcript}
      setTranscript={setTranscript}
      context={context}
      draftScope="delete-test"
      onClose={() => {}}
      onReload={reload}
    />
  );
}
function open(data = source, reload?: () => Promise<void>) {
  const view = render(<Harness data={data} reload={reload} />);
  fireEvent.click(screen.getByText("직접 추가 발화 삭제"));
  return view;
}
function remove() {
  fireEvent.click(screen.getByRole("button", { name: "이 발화 삭제" }));
}

it("대상을 미리 보고 삭제·내보내기·동일 발화 복원·다시 삭제한다", async () => {
  open();
  expect(screen.getByLabelText("삭제할 발화")).toHaveTextContent(
    "수동 화자 · 잘못 추가한 발화",
  );
  expect(api.deleteSegment).not.toHaveBeenCalled();
  remove();
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(original.text),
  );
  expect(api.deleteSegment).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      segment_id: "manual",
      revision: 4,
      structure_revision: 3,
    }),
  );
  expect(
    screen.queryByRole("button", { name: /잘못 추가한 발화/ }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "JSON" }));
  await waitFor(() =>
    expect(api.downloadRun).toHaveBeenCalledWith(context, "json"),
  );
  fireEvent.click(screen.getByText("발화 삭제 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "삭제한 발화 복원" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(manual.text),
  );
  expect(screen.getByLabelText("검토 상태")).toHaveValue("REVIEWED");
  expect(screen.getByText("저장본 · v6")).toBeInTheDocument();
  fireEvent.click(screen.getByText("발화 삭제 다시 실행"));
  fireEvent.click(screen.getByRole("button", { name: "발화 다시 삭제" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(original.text),
  );
});

it("ASR·혼합 출처·읽기 전용에는 삭제 도구가 없다", () => {
  for (const data of [
    { ...source, segments: [original] },
    {
      ...source,
      segments: [
        {
          ...manual,
          source_segment_ids: ["asr"],
          candidates: original.candidates,
        },
      ],
    },
    { ...source, segments: [{ ...manual, source_segment_ids: undefined }] },
    { ...source, writable: false },
  ]) {
    const view = render(<Harness data={data} />);
    expect(screen.queryByText("직접 추가 발화 삭제")).not.toBeInTheDocument();
    view.unmount();
  }
});

it("현재 미저장 초안은 삭제를 막고 다른 행 초안도 보존한다", async () => {
  open();
  fireEvent.click(screen.getByRole("button", { name: /자동 저장/ }));
  fireEvent.change(screen.getByLabelText("전사문"), {
    target: { value: "현재 초안" },
  });
  expect(screen.getByRole("button", { name: "이 발화 삭제" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("전사문"), {
    target: { value: manual.text },
  });
  localStorage.setItem(
    "sciencetalk-v2-delete-test-asr",
    JSON.stringify({ ...original, text: "다른 행 초안" }),
  );
  remove();
  await screen.findByText("저장하지 않은 초안이 있습니다. 저장 후 삭제하세요.");
  expect(api.deleteSegment).not.toHaveBeenCalled();
  expect(localStorage.getItem("sciencetalk-v2-delete-test-asr")).toContain(
    "다른 행 초안",
  );
});

it("삭제 중 중복을 차단하고 실패 후 같은 UUID로 재시도한다", async () => {
  let reject!: (e: Error) => void;
  vi.mocked(api.deleteSegment).mockImplementationOnce(
    () =>
      new Promise((_yes, no) => {
        reject = no;
      }),
  );
  open();
  remove();
  expect(screen.getByRole("button", { name: "삭제 중…" })).toBeDisabled();
  expect(screen.getByLabelText("전사문")).toBeDisabled();
  await act(async () => reject(new Error("연결 실패")));
  await screen.findByText("연결 실패");
  expect(screen.getByLabelText("전사문")).toHaveValue(manual.text);
  remove();
  await waitFor(() => expect(api.deleteSegment).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.deleteSegment).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.deleteSegment).mock.calls[1][1].request_id,
  );
});

it("409 충돌에서 최신 저장본을 요청하고 추가 내용을 지우지 않는다", async () => {
  const reload = vi.fn(async () => {});
  vi.mocked(api.deleteSegment).mockRejectedValueOnce(
    new ApiError("대상 변경", 409),
  );
  open(source, reload);
  remove();
  await screen.findByText("대상 변경");
  expect(reload).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("전사문")).toHaveValue(manual.text);
});

it("마지막 발화를 삭제해 빈 목록이 되어도 되돌릴 수 있다", async () => {
  vi.mocked(api.deleteSegment).mockResolvedValueOnce({
    ...deleted,
    selected_segment_id: "",
    transcript: { ...deleted.transcript, segments: [] },
  });
  open({ ...source, segments: [manual] });
  remove();
  await waitFor(() =>
    expect(screen.queryByLabelText("전사문")).not.toBeInTheDocument(),
  );
  fireEvent.click(screen.getByText("발화 삭제 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "삭제한 발화 복원" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(manual.text),
  );
});

it("삭제와 복원의 빈 전후 이력도 오류 없이 보여준다", async () => {
  vi.mocked(api.runHistory).mockResolvedValueOnce({
    items: [
      {
        id: "delete",
        segment_id: manual.id,
        editor_name: "u",
        editor_uid: "u",
        created_at: "2026-11-29T00:00:00Z",
        operation: "DELETE",
        before: manual,
        after: null,
        before_segments: [manual],
        after_segments: [],
        after_structure_revision: 4,
      },
      {
        id: "undo",
        segment_id: manual.id,
        editor_name: "u",
        editor_uid: "u",
        created_at: "2026-11-29T00:01:00Z",
        operation: "UNDO",
        undo_of_operation: "DELETE",
        before: null,
        after: manual,
        before_segments: [],
        after_segments: [manual],
        after_structure_revision: 5,
      },
    ],
    next_offset: null,
  });
  open();
  fireEvent.click(screen.getByText("수정 이력"));
  expect(
    await screen.findByText(/직접 추가 발화 삭제 · 구성 v4/),
  ).toBeInTheDocument();
  expect(screen.getByText(/발화 삭제 되돌리기 · 구성 v5/)).toBeInTheDocument();
  expect(screen.getByText("이후: 없음")).toBeInTheDocument();
  expect(screen.getByText("이전: 없음")).toBeInTheDocument();
});

it("입력 안팎의 Delete·되돌리기 키를 앱 저장 단축키로 처리하지 않는다", () => {
  open();
  for (const target of [
    screen.getByLabelText("전사문"),
    screen.getByRole("heading", { name: "전사 검토" }),
  ]) {
    for (const options of [
      { key: "Delete" },
      { key: "z", ctrlKey: true },
      { key: "z", metaKey: true },
    ]) {
      const event = new KeyboardEvent("keydown", {
        ...options,
        bubbles: true,
        cancelable: true,
      });
      fireEvent(target, event);
      expect(event.defaultPrevented).toBe(false);
    }
  }
  expect(api.deleteSegment).not.toHaveBeenCalled();
  expect(api.undoStructure).not.toHaveBeenCalled();
});
