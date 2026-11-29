import { useState } from "react";
import {
  act,
  createEvent,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import TranscriptEditor from "../components/TranscriptEditor";
import { api, ApiError } from "../services/api";
import type { Segment, StructureResult, Transcript } from "../types";

vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/api")>();
  return {
    ApiError: actual.ApiError,
    api: {
      redoStructure: vi.fn(),
      undoStructure: vi.fn(),
      runHistory: vi.fn(),
      saveRunSegment: vi.fn(),
      downloadRun: vi.fn(),
    },
  };
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const parent: Segment = {
  id: "root",
  text: "가 나",
  original_text: "가 나",
  speaker: "A",
  start_ms: 0,
  end_ms: 1000,
  revision: 3,
  status: "REVIEWED",
  reviewed_by: "u",
  agreement: "SINGLE_PROVIDER",
  candidates: [{ provider: "Cloudflare", text: "가 나" }],
  reasons: [],
};
const parts: Segment[] = [
  {
    ...parent,
    id: "a",
    text: "가 ",
    end_ms: 500,
    revision: 3,
    status: "NEEDS_REVIEW",
    reviewed_by: null,
  },
  {
    ...parent,
    id: "b",
    text: "나",
    start_ms: 500,
    revision: 3,
    status: "NEEDS_REVIEW",
    reviewed_by: null,
  },
];
const other = {
  ...parent,
  id: "other",
  text: "다른 발화",
  start_ms: 2000,
  end_ms: 3000,
  revision: 1,
};
const restored: Transcript = {
  id: "r",
  mode: "live",
  title: "합성",
  writable: true,
  structure_revision: 2,
  structure_undo: null,
  segments: [parent, other],
  edits: [],
  structure_redo: {
    event_id: "undo-split",
    operation: "SPLIT",
    can_redo: true,
    blocked_reason: "",
    current_segments: [parent],
    restored_segments: parts,
  },
};
const replayed: StructureResult = {
  operation_id: "redo-split",
  selected_segment_id: "a",
  transcript: {
    ...restored,
    structure_revision: 3,
    structure_redo: null,
    segments: [...parts, other],
    structure_undo: {
      event_id: "redo-split",
      operation: "SPLIT",
      can_undo: true,
      blocked_reason: "",
      current_segments: parts,
      restored_segments: [parent],
    },
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.mocked(api.redoStructure).mockResolvedValue(replayed);
  vi.mocked(api.undoStructure).mockResolvedValue({
    transcript: { ...restored, structure_revision: 4 },
    selected_segment_id: "root",
    operation_id: "undo-again",
  });
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});
function Harness({
  data = restored,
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
      draftScope="redo-scope"
      onClose={() => {}}
      onReload={reload}
    />
  );
}
function open(data = restored, reload?: () => Promise<void>) {
  render(<Harness data={data} reload={reload} />);
  fireEvent.click(screen.getByText("분할·병합 다시 실행"));
}

it("미리보기 후 원래 조각을 다시 실행하고 다시 되돌리며 저장본 내보내기를 연결한다", async () => {
  open();
  expect(screen.getByLabelText("다시 실행 미리보기")).toHaveTextContent("가");
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가 "),
  );
  expect(api.redoStructure).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      structure_revision: 2,
      target_event_id: "undo-split",
    }),
  );
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가 나"),
  );
  fireEvent.click(screen.getByRole("button", { name: "JSON" }));
  await waitFor(() =>
    expect(api.downloadRun).toHaveBeenCalledWith(context, "json"),
  );
});

it("분할 다음 병합의 다시 실행 후보를 갱신한다", async () => {
  vi.mocked(api.redoStructure).mockResolvedValueOnce({
    ...replayed,
    transcript: {
      ...replayed.transcript,
      structure_redo: {
        event_id: "undo-merge",
        operation: "MERGE",
        can_redo: true,
        blocked_reason: "",
        current_segments: parts,
        restored_segments: [{ ...parent, id: "merged" }],
      },
    },
  });
  open();
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가 "),
  );
  fireEvent.click(screen.getByText("분할·병합 다시 실행"));
  fireEvent.click(screen.getByRole("button", { name: "병합 다시 실행" }));
  await waitFor(() => expect(api.redoStructure).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.redoStructure).mock.calls[1][1].target_event_id).toBe(
    "undo-merge",
  );
  expect(vi.mocked(api.redoStructure).mock.calls[1][1].structure_revision).toBe(
    3,
  );
});

it("대상 저장이나 서버 차단을 반영하고 빈 후보를 안내한다", () => {
  const view = render(
    <Harness
      data={{ ...restored, segments: [{ ...parent, revision: 4 }, other] }}
    />,
  );
  fireEvent.click(screen.getByText("분할·병합 다시 실행"));
  expect(screen.getByRole("button", { name: "분할 다시 실행" })).toBeDisabled();
  expect(
    screen.getByText("되돌린 후 대상 발화가 변경되어 다시 실행할 수 없습니다."),
  ).toBeInTheDocument();
  view.unmount();
  open({ ...restored, structure_redo: null });
  expect(
    screen.getByText("다시 실행할 분할·병합이 없습니다."),
  ).toBeInTheDocument();
});

it("읽기 전용과 현재 미저장 초안에서는 실행을 막는다", () => {
  const view = render(<Harness data={{ ...restored, writable: false }} />);
  fireEvent.click(screen.getByText("분할·병합 다시 실행"));
  expect(screen.getByRole("button", { name: "분할 다시 실행" })).toBeDisabled();
  view.unmount();
  open();
  fireEvent.click(screen.getByRole("button", { name: "자동 저장 켜짐" }));
  fireEvent.change(screen.getByLabelText("전사문"), {
    target: { value: "새 초안" },
  });
  expect(screen.getByRole("button", { name: "분할 다시 실행" })).toBeDisabled();
  expect(api.redoStructure).not.toHaveBeenCalled();
});

it("다른 활성 발화의 보관 초안도 덮어쓰지 않는다", async () => {
  localStorage.setItem(
    "sciencetalk-v2-redo-scope-other",
    JSON.stringify({ ...other, text: "보관 초안" }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  await screen.findByText(
    "저장하지 않은 초안이 있습니다. 저장 후 다시 실행하세요.",
  );
  expect(api.redoStructure).not.toHaveBeenCalled();
});

it("네트워크 실패 뒤 UUID를 재사용하고 처리 중 중복 실행을 막는다", async () => {
  let reject!: (e: Error) => void;
  vi.mocked(api.redoStructure).mockImplementationOnce(
    () =>
      new Promise((_yes, no) => {
        reject = no;
      }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  expect(screen.getByRole("button", { name: "분할 다시 실행" })).toBeDisabled();
  await act(async () => reject(new Error("연결 오류")));
  await screen.findByText("연결 오류");
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  await waitFor(() => expect(api.redoStructure).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.redoStructure).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.redoStructure).mock.calls[1][1].request_id,
  );
});

it("409는 저장본을 다시 읽고 기존 초안을 유지한다", async () => {
  const reload = vi.fn(async () => {});
  vi.mocked(api.redoStructure).mockRejectedValueOnce(
    new ApiError("다시 실행 충돌", 409),
  );
  open(restored, reload);
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  await screen.findByText("다시 실행 충돌");
  expect(reload).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("전사문")).toHaveValue("가 나");
});

it("다시 살아난 조각의 예전 초안을 자동 저장하지 않는다", async () => {
  localStorage.setItem(
    "sciencetalk-v2-redo-scope-a",
    JSON.stringify({ ...parts[0], text: "예전 조각 초안", revision: 1 }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("예전 조각 초안"),
  );
  expect(
    screen.getByText("저장본이 바뀌었습니다. 초안을 유지했습니다."),
  ).toBeInTheDocument();
  expect(api.saveRunSegment).not.toHaveBeenCalled();
});

it("구조 단축키와 안내를 제거하고 버튼 실행은 유지한다", async () => {
  render(<Harness data={replayed.transcript} />);
  const target = screen.getByRole("heading", { name: "전사 검토" });
  for (const keys of [
    { key: "z", ctrlKey: true },
    { key: "z", metaKey: true },
    { key: "z", ctrlKey: true, shiftKey: true },
    { key: "y", ctrlKey: true },
  ]) {
    const event = createEvent.keyDown(target, {
      ...keys,
      bubbles: true,
      cancelable: true,
    });
    fireEvent(target, event);
    expect(event.defaultPrevented).toBe(false);
  }
  expect(api.undoStructure).not.toHaveBeenCalled();
  expect(api.redoStructure).not.toHaveBeenCalled();
  expect(screen.queryByText(/입력칸 밖/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
  const button = screen.getByRole("button", { name: "마지막 분할 되돌리기" });
  expect(button).not.toHaveAttribute("aria-keyshortcuts");
  fireEvent.click(button);
  await waitFor(() => expect(api.undoStructure).toHaveBeenCalledTimes(1));
});
