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
import type { Segment, Transcript } from "../types";

vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/api")>();
  return {
    ApiError: actual.ApiError,
    api: {
      undoStructure: vi.fn(),
      redoStructure: vi.fn(),
      saveRunSegment: vi.fn(),
      runHistory: vi.fn(),
      downloadRun: vi.fn(),
    },
  };
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const parent: Segment = {
  id: "root",
  text: "원래 발화",
  original_text: "원래 발화",
  speaker: "A",
  start_ms: 0,
  end_ms: 1000,
  revision: 3,
  status: "REVIEWED",
  reviewed_by: "u",
  reasons: [],
  agreement: "SINGLE_PROVIDER",
  candidates: [{ provider: "Cloudflare", text: "원래 발화" }],
};
const parts: Segment[] = [
  {
    ...parent,
    id: "a",
    text: "원래 ",
    end_ms: 500,
    revision: 1,
    status: "NEEDS_REVIEW",
    reviewed_by: null,
  },
  {
    ...parent,
    id: "b",
    text: "발화",
    start_ms: 500,
    revision: 1,
    status: "NEEDS_REVIEW",
    reviewed_by: null,
  },
];
const divided: Transcript = {
  id: "r",
  title: "합성",
  mode: "live",
  writable: true,
  structure_revision: 1,
  edits: [],
  segments: parts,
  structure_redo: null,
  structure_undo: {
    event_id: "split",
    operation: "SPLIT",
    can_undo: true,
    blocked_reason: "",
    current_segments: parts,
    restored_segments: [parent],
  },
};
const restored: Transcript = {
  ...divided,
  structure_revision: 2,
  segments: [parent],
  structure_undo: null,
  structure_redo: {
    event_id: "undo-split",
    operation: "SPLIT",
    can_redo: true,
    blocked_reason: "",
    current_segments: [parent],
    restored_segments: parts,
  },
};
function Harness({
  data = divided,
  reload,
  live = true,
}: {
  data?: Transcript;
  reload?: () => Promise<void>;
  live?: boolean;
}) {
  const [transcript, setTranscript] = useState(data);
  return (
    <TranscriptEditor
      transcript={transcript}
      setTranscript={setTranscript}
      context={live ? context : undefined}
      draftScope="shortcuts"
      onClose={() => {}}
      onReload={reload}
    />
  );
}
function root() {
  return screen.getByRole("region", { name: "전사 편집기" });
}
function press(target: Element, init: KeyboardEventInit = {}) {
  const event = createEvent.keyDown(target, {
    key: "z",
    ctrlKey: true,
    bubbles: true,
    cancelable: true,
    ...init,
  });
  fireEvent(target, event);
  return event;
}
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.mocked(api.undoStructure).mockResolvedValue({
    transcript: restored,
    selected_segment_id: "root",
    operation_id: "undo",
  });
  vi.mocked(api.redoStructure).mockResolvedValue({
    transcript: { ...divided, structure_revision: 3 },
    selected_segment_id: "a",
    operation_id: "redo",
  });
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});

it.each([
  { ctrlKey: true },
  { ctrlKey: false, metaKey: true },
  { key: "Z", ctrlKey: true },
  { key: "ㅋ", code: "KeyZ", ctrlKey: true },
])("입력칸 밖 되돌리기 %j는 현재 후보와 버전을 저장한다", async (keys) => {
  render(<Harness />);
  expect(press(root(), keys).defaultPrevented).toBe(true);
  await screen.findByText("분할 되돌리기 완료");
  expect(api.undoStructure).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      structure_revision: 1,
      target_event_id: "split",
    }),
  );
  expect(screen.getByLabelText("전사문")).toHaveValue("원래 발화");
});

it.each([
  { shiftKey: true },
  { ctrlKey: false, metaKey: true, shiftKey: true },
  { key: "y" },
])("다시 실행 %j는 기본 동작을 막고 같은 저장 경로를 쓴다", async (keys) => {
  render(<Harness data={restored} />);
  expect(press(root(), keys).defaultPrevented).toBe(true);
  await screen.findByText("분할 다시 실행 완료");
  expect(api.redoStructure).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      structure_revision: 2,
      target_event_id: "undo-split",
    }),
  );
});

it("전사문·화자·시각·선택 상자의 기본 undo/redo를 가로채지 않는다", () => {
  render(<Harness />);
  const fields = [
    screen.getByLabelText("전사문"),
    screen.getByLabelText("화자"),
    screen.getByLabelText("시작(초)"),
    screen.getByLabelText("검토 상태"),
  ];
  for (const field of fields) {
    for (const keys of [
      {},
      { shiftKey: true },
      { key: "y" },
      { ctrlKey: false, metaKey: true },
    ]) {
      expect(press(field, keys).defaultPrevented).toBe(false);
    }
  }
  expect(api.undoStructure).not.toHaveBeenCalled();
  expect(api.redoStructure).not.toHaveBeenCalled();
});

it("중첩 contenteditable·사용자 입력 역할·대화상자도 보호한다", () => {
  render(<Harness />);
  const containers = [
    '<div contenteditable="true"><span>입력</span></div>',
    '<div contenteditable="plaintext-only"><span>입력</span></div>',
    '<div contenteditable="true"><span contenteditable="false">선택</span></div>',
    '<div role="textbox"><span>입력</span></div>',
    '<div role="combobox"><span>선택</span></div>',
    '<div role="searchbox"><span>검색</span></div>',
    '<div role="spinbutton"><span>시각</span></div>',
    '<div role="dialog"><button>대화상자</button></div>',
  ];
  for (const html of containers) {
    const host = document.createElement("div");
    host.innerHTML = html;
    root().append(host);
    expect(press(host.querySelector("span,button")!).defaultPrevented).toBe(
      false,
    );
    host.remove();
  }
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it("Shadow DOM 입력도 합성 이벤트의 실제 경로로 보호한다", () => {
  render(<Harness />);
  const host = document.createElement("div");
  root().append(host);
  const shadow = host.attachShadow({ mode: "open" });
  const input = document.createElement("input");
  shadow.append(input);
  expect(press(input, { composed: true }).defaultPrevented).toBe(false);
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it.each([
  { isComposing: true },
  { key: "Process", code: "KeyZ" },
  { key: "Dead", code: "KeyZ" },
  { keyCode: 229 },
  { repeat: true },
  { altKey: true },
  { ctrlKey: false },
  { metaKey: true },
  { key: "x" },
  { key: "y", shiftKey: true },
  { key: "y", ctrlKey: false, metaKey: true },
])("조합·길게 누름·다른 단축키 %j는 실행하지 않는다", (keys) => {
  render(<Harness />);
  expect(press(root(), keys).defaultPrevented).toBe(false);
  expect(api.undoStructure).not.toHaveBeenCalled();
  expect(api.redoStructure).not.toHaveBeenCalled();
});

it("이미 처리한 이벤트와 편집기 밖·닫은 뒤 키는 실행하지 않는다", () => {
  const view = render(<Harness />);
  const button = screen.getByRole("button", { name: "닫기" });
  button.addEventListener("keydown", (event) => event.preventDefault());
  press(button);
  expect(api.undoStructure).not.toHaveBeenCalled();
  expect(press(document.body).defaultPrevented).toBe(false);
  view.unmount();
  expect(press(document.body).defaultPrevented).toBe(false);
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it.each([
  { ...divided, writable: false },
  { ...divided, structure_undo: null },
  {
    ...divided,
    structure_undo: { ...divided.structure_undo!, can_undo: false },
  },
  { ...divided, segments: [{ ...parts[0], revision: 2 }, parts[1]] },
])("권한·후보·대상 버전이 허용하지 않으면 단축키도 저장하지 않는다", (data) => {
  render(<Harness data={data} />);
  expect(press(root()).defaultPrevented).toBe(false);
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it("미저장 현재 초안과 다른 발화의 로컬 초안을 보호한다", async () => {
  const view = render(<Harness />);
  fireEvent.click(screen.getByRole("button", { name: "자동 저장 켜짐" }));
  fireEvent.change(screen.getByLabelText("전사문"), {
    target: { value: "새 초안" },
  });
  expect(press(root()).defaultPrevented).toBe(false);
  expect(api.undoStructure).not.toHaveBeenCalled();
  view.unmount();
  localStorage.clear();
  localStorage.setItem(
    "sciencetalk-v2-shortcuts-b",
    JSON.stringify({ ...parts[1], text: "다른 초안" }),
  );
  render(<Harness />);
  press(root());
  await screen.findByText("저장하지 않은 초안이 있습니다. 저장 후 되돌리세요.");
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it("처리 중 키와 클릭의 중복 요청을 막고 실패 뒤 같은 UUID로 재시도한다", async () => {
  let reject!: (error: Error) => void;
  vi.mocked(api.undoStructure).mockImplementationOnce(
    () =>
      new Promise((_yes, no) => {
        reject = no;
      }),
  );
  render(<Harness />);
  press(root());
  press(root());
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  expect(api.undoStructure).toHaveBeenCalledTimes(1);
  await act(async () => reject(new Error("연결 오류")));
  await screen.findByText("연결 오류");
  press(root());
  await screen.findByText("분할 되돌리기 완료");
  expect(vi.mocked(api.undoStructure).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.undoStructure).mock.calls[1][1].request_id,
  );
});

it("구성 변경으로 사라진 포커스를 복구해 연속 undo/redo가 가능하다", async () => {
  render(<Harness />);
  const summary = screen.getByText("분할·병합 되돌리기");
  fireEvent.click(summary);
  const button = screen.getByRole("button", { name: "마지막 분할 되돌리기" });
  button.focus();
  press(button);
  await screen.findByText("분할 되돌리기 완료");
  expect(root()).toHaveFocus();
  press(document.activeElement!, { key: "y" });
  await screen.findByText("분할 다시 실행 완료");
  expect(api.redoStructure).toHaveBeenCalledTimes(1);
});

it("409 재조회와 최신 후보를 사용한다", async () => {
  const reload = vi.fn(async () => {});
  vi.mocked(api.undoStructure).mockRejectedValueOnce(
    new ApiError("구성 충돌", 409),
  );
  render(<Harness reload={reload} />);
  press(root());
  await screen.findByText("구성 충돌");
  expect(reload).toHaveBeenCalledTimes(1);
  press(root());
  await screen.findByText("분할 되돌리기 완료");
  press(root(), { key: "y" });
  await screen.findByText("분할 다시 실행 완료");
  expect(vi.mocked(api.redoStructure).mock.calls[0][1].structure_revision).toBe(
    2,
  );
});

it("처리 중 사용자가 다른 곳으로 옮긴 포커스를 빼앗지 않는다", async () => {
  let resolve!: (value: Awaited<ReturnType<typeof api.undoStructure>>) => void;
  vi.mocked(api.undoStructure).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  render(<Harness />);
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
  const button = screen.getByRole("button", { name: "마지막 분할 되돌리기" });
  button.focus();
  press(button);
  const close = screen.getByRole("button", { name: "닫기" });
  close.focus();
  await act(async () =>
    resolve({
      transcript: restored,
      selected_segment_id: "root",
      operation_id: "undo",
    }),
  );
  expect(close).toHaveFocus();
});

it("합성 샘플에서는 단축키가 실제 저장을 시작하지 않는다", () => {
  render(<Harness live={false} />);
  expect(press(root()).defaultPrevented).toBe(false);
  expect(api.undoStructure).not.toHaveBeenCalled();
});
