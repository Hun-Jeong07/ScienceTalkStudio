import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import DeletedUtterancesPanel from "../components/DeletedUtterancesPanel";
import TranscriptEditor from "../components/TranscriptEditor";
import { api, ApiError } from "../services/api";
import type { DeletedUtterances, Segment, Transcript } from "../types";

vi.mock("../services/api", async (original) => ({
  ApiError: (await original<typeof import("../services/api")>()).ApiError,
  api: {
    deletedSegments: vi.fn(),
    restoreSegment: vi.fn(),
    restoreSegments: vi.fn(),
    undoStructure: vi.fn(),
    redoStructure: vi.fn(),
    waveform: vi.fn(),
    runHistory: vi.fn(),
    downloadRun: vi.fn(),
  },
}));
const context = { project_id: "p", job_id: "j", run_id: "r" };
const manual: Segment = {
  id: "first",
  text: "  먼저 삭제한 발화  ",
  speaker: "화자 A",
  start_ms: 1000,
  end_ms: 1500,
  original_text: "",
  candidates: [],
  source_segment_ids: [],
  manually_added: true,
  agreement: "HUMAN_ADDED",
  revision: 2,
  status: "REVIEWED",
  reviewed_by: "u",
  reasons: [],
};
const source: Transcript = {
  id: "r",
  title: "합성",
  mode: "live",
  writable: true,
  segments: [],
  edits: [],
  structure_revision: 4,
  source: {
    provider: "cloudflare",
    model: "test",
    source_sha256: "audio",
    result_sha256: "result",
  },
};
const response: DeletedUtterances = {
  structure_revision: 4,
  segment_revisions: {},
  source_sha256: "audio",
  result_sha256: "result",
  items: [
    {
      segment: {
        ...manual,
        id: "second",
        text: "나중 삭제한 발화",
        speaker: "화자 B",
        start_ms: 2000,
        end_ms: 2400,
      },
      deletion_event_id: "delete2",
      deleted_at: "2026-11-30T00:01:00Z",
      deleted_by: "연구자",
      can_restore: true,
      blocked_reason: "",
    },
    {
      segment: manual,
      deletion_event_id: "delete1",
      deleted_at: "2026-11-30T00:00:00Z",
      deleted_by: "연구자",
      can_restore: true,
      blocked_reason: "",
    },
  ],
};
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
  vi.mocked(api.deletedSegments).mockResolvedValue(response);
  vi.mocked(api.restoreSegment).mockResolvedValue({
    operation_id: "restore",
    selected_segment_id: "first",
    transcript: {
      ...source,
      structure_revision: 5,
      segments: [{ ...manual, revision: 3 }],
      structure_undo: {
        event_id: "restore",
        operation: "RESTORE",
        can_undo: true,
        blocked_reason: "",
        current_segments: [{ ...manual, revision: 3 }],
        restored_segments: [],
      },
    },
  });
  vi.mocked(api.undoStructure).mockResolvedValue({
    operation_id: "undo",
    selected_segment_id: "",
    transcript: {
      ...source,
      structure_revision: 6,
      structure_redo: {
        event_id: "undo",
        operation: "RESTORE",
        can_redo: true,
        blocked_reason: "",
        current_segments: [],
        restored_segments: [{ ...manual, revision: 3 }],
      },
    },
  });
  vi.mocked(api.redoStructure).mockResolvedValue({
    operation_id: "redo",
    selected_segment_id: "first",
    transcript: {
      ...source,
      structure_revision: 7,
      segments: [{ ...manual, revision: 5 }],
    },
  });
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
const onRestore = vi.fn(async () => {}),
  onPlay = vi.fn();
function open(props = {}) {
  const view = render(
    <DeletedUtterancesPanel
      context={context}
      transcript={source}
      disabled={false}
      onRestore={onRestore}
      onPlay={onPlay}
      {...props}
    />,
  );
  fireEvent.click(screen.getByText("삭제한 발화"));
  return view;
}
async function load() {
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 불러오기" }));
  await screen.findByText("삭제한 직접 추가 발화 2개");
}
function chooseFirst() {
  fireEvent.click(
    screen.getByRole("button", {
      name: /화자 A · 0:01.0–0:01.5 먼저 삭제한 발화/,
    }),
  );
}

it("명시적으로 목록을 읽고 예전 항목을 선택해 듣고 정확한 버전으로 복원한다", async () => {
  open();
  expect(api.deletedSegments).not.toHaveBeenCalled();
  await load();
  expect(
    screen.queryByRole("button", { name: "선택 발화 복원" }),
  ).not.toBeInTheDocument();
  chooseFirst();
  fireEvent.click(screen.getByRole("button", { name: "삭제 발화 구간 듣기" }));
  expect(onPlay).toHaveBeenCalledWith({ start_ms: 1000, end_ms: 1500 });
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  await waitFor(() =>
    expect(onRestore).toHaveBeenCalledWith({
      structure_revision: 4,
      segment_revisions: {},
      segment_id: "first",
      revision: 2,
      deletion_event_id: "delete1",
    }),
  );
});

it("검색·더 보기·선택 변경에서 대상이 명확하고 닫아도 저장하지 않는다", async () => {
  vi.mocked(api.deletedSegments).mockResolvedValueOnce({
    ...response,
    items: Array.from({ length: 25 }, (_, i) => ({
      ...response.items[1],
      segment: { ...manual, id: `item${i}`, text: `삭제 항목 ${i}` },
    })),
  });
  open();
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 불러오기" }));
  const list = await screen.findByLabelText("삭제한 발화 목록");
  await waitFor(() =>
    expect(within(list).getAllByRole("button")).toHaveLength(10),
  );
  fireEvent.click(screen.getByRole("button", { name: "삭제 발화 더 보기" }));
  expect(within(list).getAllByRole("button")).toHaveLength(20);
  fireEvent.change(screen.getByLabelText("삭제 발화 검색"), {
    target: { value: "항목 24" },
  });
  fireEvent.click(within(list).getByRole("button"));
  expect(screen.getByLabelText("선택한 삭제 발화")).toHaveTextContent(
    "삭제 항목 24",
  );
  fireEvent.click(screen.getByText("삭제한 발화"));
  expect(onRestore).not.toHaveBeenCalled();
});

it.each([
  { structure_revision: 3 },
  { segment_revisions: { stale: 1 } },
  { source_sha256: "other" },
])("저장본/원본과 다른 목록 응답은 거절한다 %j", async (changes) => {
  vi.mocked(api.deletedSegments).mockResolvedValueOnce({
    ...response,
    ...changes,
  });
  open();
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 불러오기" }));
  await screen.findByText(/저장본이 바뀌었습니다/);
  expect(screen.queryByLabelText("삭제한 발화 목록")).not.toBeInTheDocument();
});

it("읽기 전용은 목록/듣기만 제공하고 겹침 사유는 복원을 막는다", async () => {
  const view = open({ onRestore: undefined });
  await load();
  chooseFirst();
  expect(
    screen.queryByRole("button", { name: "선택 발화 복원" }),
  ).not.toBeInTheDocument();
  view.unmount();
  vi.mocked(api.deletedSegments).mockResolvedValueOnce({
    ...response,
    items: [
      {
        ...response.items[1],
        can_restore: false,
        blocked_reason: "기존 발화와 시각이 겹칩니다.",
      },
    ],
  });
  open();
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 불러오기" }));
  await screen.findByText("삭제한 직접 추가 발화 1개");
  chooseFirst();
  expect(screen.getByRole("button", { name: "선택 발화 복원" })).toBeDisabled();
  expect(screen.getByText(/시각이 겹칩니다/)).toBeInTheDocument();
});

it("목록 오류 재시도와 화면 종료 시 요청 취소를 처리한다", async () => {
  vi.mocked(api.deletedSegments).mockRejectedValueOnce(new Error("조회 실패"));
  const view = open();
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 불러오기" }));
  await screen.findByText("조회 실패");
  await load();
  vi.mocked(api.deletedSegments).mockImplementationOnce(
    () => new Promise(() => {}),
  );
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 새로고침" }));
  expect(
    screen.getByRole("button", { name: "목록 불러오는 중…" }),
  ).toBeDisabled();
  const signal = vi.mocked(api.deletedSegments).mock.calls.at(-1)![1]!;
  view.unmount();
  expect(signal.aborted).toBe(true);
});

function Harness({
  reload,
  initial = source,
}: {
  reload?: () => Promise<void>;
  initial?: Transcript;
}) {
  const [transcript, setTranscript] = useState(initial);
  return (
    <TranscriptEditor
      transcript={transcript}
      setTranscript={setTranscript}
      context={context}
      draftScope="selected-restore"
      onClose={() => {}}
      onReload={reload}
    />
  );
}
function editor(initial = source, reload?: () => Promise<void>) {
  render(<Harness initial={initial} reload={reload} />);
  fireEvent.click(screen.getByText("삭제한 발화"));
}
it("빈 편집기에서도 선택 복원·되돌리기·다시 실행 후 같은 발화를 편집한다", async () => {
  editor();
  await load();
  chooseFirst();
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(manual.text),
  );
  expect(screen.getByLabelText("검토 상태")).toHaveValue("REVIEWED");
  fireEvent.click(screen.getByText("발화 복원 되돌리기"));
  fireEvent.click(
    screen.getByRole("button", { name: "복원한 발화 다시 삭제" }),
  );
  await waitFor(() =>
    expect(screen.queryByLabelText("전사문")).not.toBeInTheDocument(),
  );
  fireEvent.click(screen.getByText("발화 복원 다시 실행"));
  fireEvent.click(screen.getByRole("button", { name: "발화 다시 복원" }));
  await waitFor(() =>
    expect(screen.getByText("저장본 · v5")).toBeInTheDocument(),
  );
});

it("복원 중 중복을 차단하고 네트워크 실패 재시도 UUID를 유지한다", async () => {
  let reject!: (e: Error) => void;
  vi.mocked(api.restoreSegment).mockImplementationOnce(
    () =>
      new Promise((_yes, no) => {
        reject = no;
      }),
  );
  editor();
  await load();
  chooseFirst();
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  expect(screen.getByRole("button", { name: "복원 중…" })).toBeDisabled();
  await act(async () => reject(new Error("저장 실패")));
  await screen.findByText("저장 실패");
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  await waitFor(() => expect(api.restoreSegment).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.restoreSegment).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.restoreSegment).mock.calls[1][1].request_id,
  );
});

it("활성 발화 초안 보호와 409 최신본 조회를 유지하고 단축키는 처리하지 않는다", async () => {
  const reload = vi.fn(async () => {});
  editor(source, reload);
  await load();
  chooseFirst();
  const key = new KeyboardEvent("keydown", {
    key: "z",
    ctrlKey: true,
    bubbles: true,
    cancelable: true,
  });
  fireEvent(screen.getByRole("heading", { name: "전사 검토" }), key);
  expect(key.defaultPrevented).toBe(false);
  expect(api.restoreSegment).not.toHaveBeenCalled();
  vi.mocked(api.restoreSegment).mockRejectedValueOnce(
    new ApiError("삭제 상태 변경", 409),
  );
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  await screen.findByText("삭제 상태 변경");
  expect(reload).toHaveBeenCalledTimes(1);
});

it("다른 활성 발화의 로컬 초안을 지우거나 덮어쓰지 않고 선택 복원을 막는다", async () => {
  const active = { ...manual, id: "active", text: "현재 발화", revision: 1 };
  vi.mocked(api.deletedSegments).mockResolvedValueOnce({
    ...response,
    segment_revisions: { active: 1 },
  });
  editor({ ...source, segments: [active] });
  await load();
  chooseFirst();
  localStorage.setItem(
    "sciencetalk-v2-selected-restore-active",
    JSON.stringify({ ...active, text: "보호할 초안" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  await screen.findByText("저장하지 않은 초안이 있습니다. 저장 후 복원하세요.");
  expect(api.restoreSegment).not.toHaveBeenCalled();
  expect(
    localStorage.getItem("sciencetalk-v2-selected-restore-active"),
  ).toContain("보호할 초안");
});

const onRestoreBatch = vi.fn(async (_data: unknown) => {});
function checkBoth() {
  fireEvent.click(screen.getByRole("checkbox", { name: /화자 A .*복원 선택/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /화자 B .*복원 선택/ }));
}

it("체크한 여러 항목을 미리 보고 하나의 요청으로 복원한다", async () => {
  open({ onRestoreBatch });
  await load();
  checkBoth();
  expect(screen.getByText("2개 선택")).toBeInTheDocument();
  expect(screen.getByText("복원할 2개 미리보기")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "선택 2개 복원" }));
  await waitFor(() =>
    expect(onRestoreBatch).toHaveBeenCalledWith({
      structure_revision: 4,
      segment_revisions: {},
      items: [
        { segment_id: "second", revision: 2, deletion_event_id: "delete2" },
        { segment_id: "first", revision: 2, deletion_event_id: "delete1" },
      ],
    }),
  );
  expect(onRestore).not.toHaveBeenCalled();
});

it("검색 밖 선택 수를 알리고 선택 해제로 숨은 항목도 해제한다", async () => {
  open({ onRestoreBatch });
  await load();
  checkBoth();
  fireEvent.change(screen.getByLabelText("삭제 발화 검색"), {
    target: { value: "나중" },
  });
  expect(screen.getByText("2개 선택 · 검색 밖 1개")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "선택 해제" }));
  expect(screen.getByText("0개 선택")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /선택.*복원/ }),
  ).not.toBeInTheDocument();
  expect(onRestoreBatch).not.toHaveBeenCalled();
});

it("표시된 복원 가능 항목만 선택하고 25개를 넘는 선택을 거절한다", async () => {
  vi.mocked(api.deletedSegments).mockResolvedValueOnce({
    ...response,
    items: Array.from({ length: 30 }, (_, i) => ({
      ...response.items[1],
      segment: { ...manual, id: `id${i}`, text: `항목 ${i}` },
    })),
  });
  open({ onRestoreBatch });
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 불러오기" }));
  await screen.findByText("삭제한 직접 추가 발화 30개");
  fireEvent.click(screen.getByRole("button", { name: "표시된 항목 선택" }));
  expect(screen.getByText("10개 선택")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "삭제 발화 더 보기" }));
  fireEvent.click(screen.getByRole("button", { name: "표시된 항목 선택" }));
  expect(screen.getByText("20개 선택")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "삭제 발화 더 보기" }));
  fireEvent.click(screen.getByRole("button", { name: "표시된 항목 선택" }));
  expect(
    screen.getByText("한 번에 최대 25개를 복원할 수 있습니다."),
  ).toBeInTheDocument();
  expect(screen.getByText("20개 선택")).toBeInTheDocument();
});

it("충돌한 일괄 복원은 선택을 유지하며 처리 중 중복과 변경을 막는다", async () => {
  let reject!: (e: Error) => void;
  onRestoreBatch.mockImplementationOnce(
    () =>
      new Promise((_yes, no) => {
        reject = no;
      }),
  );
  open({ onRestoreBatch });
  await load();
  checkBoth();
  fireEvent.click(screen.getByRole("button", { name: "선택 2개 복원" }));
  expect(screen.getByRole("button", { name: "복원 중…" })).toBeDisabled();
  expect(
    screen
      .getAllByRole("checkbox")
      .every((input) => (input as HTMLInputElement).disabled),
  ).toBe(true);
  await act(async () => reject(new Error("겹침으로 전체 저장 취소")));
  await screen.findByText("겹침으로 전체 저장 취소");
  expect(
    screen
      .getAllByRole("checkbox")
      .every((input) => (input as HTMLInputElement).checked),
  ).toBe(true);
});

it("차단된 항목은 체크하거나 표시 항목 선택으로 포함할 수 없다", async () => {
  vi.mocked(api.deletedSegments).mockResolvedValueOnce({
    ...response,
    items: [
      response.items[0],
      { ...response.items[1], can_restore: false, blocked_reason: "시각 겹침" },
    ],
  });
  open({ onRestoreBatch });
  await load();
  expect(
    screen.getByRole("checkbox", { name: /화자 A .*복원 선택/ }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "표시된 항목 선택" }));
  expect(screen.getByText("1개 선택")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  await waitFor(() =>
    expect(onRestore).toHaveBeenCalledWith(
      expect.objectContaining({ segment_id: "second" }),
    ),
  );
  expect(onRestoreBatch).not.toHaveBeenCalled();
});

it("편집기의 일괄 복원은 같은 UUID 재시도와 묶음 되돌리기를 연결한다", async () => {
  const second = response.items[0].segment;
  vi.mocked(api.restoreSegments)
    .mockRejectedValueOnce(new Error("일시 저장 실패"))
    .mockResolvedValueOnce({
      operation_id: "batch",
      selected_segment_id: "first",
      transcript: {
        ...source,
        structure_revision: 5,
        segments: [
          { ...manual, revision: 3 },
          { ...second, revision: 3 },
        ],
        structure_undo: {
          event_id: "batch",
          operation: "RESTORE",
          can_undo: true,
          blocked_reason: "",
          current_segments: [
            { ...manual, revision: 3 },
            { ...second, revision: 3 },
          ],
          restored_segments: [],
        },
      },
    });
  editor();
  await load();
  checkBoth();
  fireEvent.click(screen.getByRole("button", { name: "선택 2개 복원" }));
  await screen.findByText("일시 저장 실패");
  fireEvent.click(screen.getByRole("button", { name: "선택 2개 복원" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(manual.text),
  );
  expect(vi.mocked(api.restoreSegments).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.restoreSegments).mock.calls[1][1].request_id,
  );
  expect(api.restoreSegments).toHaveBeenCalledTimes(2);
  vi.mocked(api.undoStructure).mockResolvedValueOnce({
    operation_id: "undo-batch",
    selected_segment_id: "",
    transcript: {
      ...source,
      structure_revision: 6,
      structure_redo: {
        event_id: "undo-batch",
        operation: "RESTORE",
        can_redo: true,
        blocked_reason: "",
        current_segments: [],
        restored_segments: [
          { ...manual, revision: 3 },
          { ...second, revision: 3 },
        ],
      },
    },
  });
  vi.mocked(api.redoStructure).mockResolvedValueOnce({
    operation_id: "redo-batch",
    selected_segment_id: "first",
    transcript: {
      ...source,
      structure_revision: 7,
      segments: [
        { ...manual, revision: 5 },
        { ...second, revision: 5 },
      ],
    },
  });
  fireEvent.click(screen.getByText("발화 복원 되돌리기"));
  fireEvent.click(
    screen.getByRole("button", { name: "복원한 발화 다시 삭제" }),
  );
  await waitFor(() =>
    expect(screen.queryByLabelText("전사문")).not.toBeInTheDocument(),
  );
  fireEvent.click(screen.getByText("발화 복원 다시 실행"));
  fireEvent.click(screen.getByRole("button", { name: "발화 다시 복원" }));
  await waitFor(() =>
    expect(screen.getByText("저장본 · v5")).toBeInTheDocument(),
  );
  expect(
    screen.getByRole("button", { name: /화자 B.*나중 삭제한 발화/ }),
  ).toBeInTheDocument();
});
