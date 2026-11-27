import { useState } from "react";
import {
  act,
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
      undoStructure: vi.fn(),
      runHistory: vi.fn(),
      saveRunSegment: vi.fn(),
      downloadRun: vi.fn(),
    },
  };
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const base: Segment = {
  id: "root",
  text: "가 나",
  original_text: "가 나",
  speaker: "화자 A",
  start_ms: 0,
  end_ms: 1000,
  revision: 2,
  status: "REVIEWED",
  reviewed_by: "u",
  agreement: "SINGLE_PROVIDER",
  candidates: [{ provider: "Cloudflare", text: "가 나" }],
  reasons: [],
};
const a: Segment = {
  ...base,
  id: "a",
  text: "가 ",
  end_ms: 500,
  revision: 1,
  status: "NEEDS_REVIEW",
  reviewed_by: null,
};
const b: Segment = {
  ...base,
  id: "b",
  text: "나",
  start_ms: 500,
  revision: 1,
  status: "NEEDS_REVIEW",
  reviewed_by: null,
};
const other: Segment = {
  ...base,
  id: "other",
  text: "다른 발화",
  start_ms: 1000,
  end_ms: 2000,
  revision: 1,
};
const divided: Transcript = {
  id: "r",
  title: "합성",
  mode: "live",
  writable: true,
  structure_revision: 1,
  segments: [a, b, other],
  edits: [],
  structure_undo: {
    event_id: "split-event",
    operation: "SPLIT",
    can_undo: true,
    blocked_reason: "",
    current_segments: [a, b],
    restored_segments: [base],
  },
};
const restored: StructureResult = {
  operation_id: "undo-event",
  selected_segment_id: "root",
  transcript: {
    ...divided,
    structure_revision: 2,
    segments: [{ ...base, revision: 4 }, other],
    structure_undo: null,
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.mocked(api.undoStructure).mockResolvedValue(restored);
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});
function Harness({
  data = divided,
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
      draftScope="undo-scope"
      onClose={() => {}}
      onReload={reload}
    />
  );
}
function open(data = divided, reload?: () => Promise<void>) {
  render(<Harness data={data} reload={reload} />);
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
}

it("되돌리기 미리보기와 원래 발화·검토 상태를 복원하고 최신 저장본을 내보낸다", async () => {
  open();
  expect(screen.getByLabelText("되돌리기 미리보기")).toHaveTextContent("가 나");
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가 나"),
  );
  expect(api.undoStructure).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      structure_revision: 1,
      target_event_id: "split-event",
    }),
  );
  expect(screen.getByLabelText("검토 상태")).toHaveValue("REVIEWED");
  expect(screen.getByText("되돌릴 분할·병합이 없습니다.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "JSON" }));
  await waitFor(() =>
    expect(api.downloadRun).toHaveBeenCalledWith(context, "json"),
  );
});

it("마지막 병합부터 연속해서 되돌린다", async () => {
  const merged = { ...a, id: "m", text: "가 나", end_ms: 1000 };
  const joined: Transcript = {
    ...divided,
    structure_revision: 2,
    segments: [merged, other],
    structure_undo: {
      event_id: "merge-event",
      operation: "MERGE",
      can_undo: true,
      blocked_reason: "",
      current_segments: [merged],
      restored_segments: [a, b],
    },
  };
  const afterMerge: Transcript = {
    ...divided,
    structure_revision: 3,
    segments: [{ ...a, revision: 3 }, { ...b, revision: 3 }, other],
    structure_undo: {
      ...divided.structure_undo!,
      current_segments: [
        { ...a, revision: 3 },
        { ...b, revision: 3 },
      ],
    },
  };
  vi.mocked(api.undoStructure).mockResolvedValueOnce({
    transcript: afterMerge,
    selected_segment_id: "a",
    operation_id: "u1",
  });
  open(joined);
  fireEvent.click(screen.getByRole("button", { name: "마지막 병합 되돌리기" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가 "),
  );
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await waitFor(() => expect(api.undoStructure).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.undoStructure).mock.calls[1][1].structure_revision).toBe(
    3,
  );
});

it("대상 발화의 후속 저장·서버 차단·읽기 전용에서는 되돌릴 수 없다", async () => {
  open({
    ...divided,
    segments: [{ ...a, revision: 2, text: "새 내용" }, b, other],
  });
  expect(
    screen.getByRole("button", { name: "마지막 분할 되돌리기" }),
  ).toBeDisabled();
  expect(
    screen.getByText("분할·병합 후 대상 발화가 변경되어 되돌릴 수 없습니다."),
  ).toBeInTheDocument();
});

it("공유 사용자와 미저장 초안을 보호한다", () => {
  const view = render(<Harness data={{ ...divided, writable: false }} />);
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
  expect(
    screen.getByRole("button", { name: "마지막 분할 되돌리기" }),
  ).toBeDisabled();
  view.unmount();
  open();
  fireEvent.click(screen.getByRole("button", { name: "자동 저장 켜짐" }));
  fireEvent.change(screen.getByLabelText("전사문"), {
    target: { value: "작성 중 초안" },
  });
  expect(
    screen.getByRole("button", { name: "마지막 분할 되돌리기" }),
  ).toBeDisabled();
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it("다른 활성 발화의 복구 초안도 검사하고 되돌리기를 보내지 않는다", async () => {
  localStorage.setItem(
    "sciencetalk-v2-undo-scope-other",
    JSON.stringify({ ...other, text: "다른 초안" }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await screen.findByText("저장하지 않은 초안이 있습니다. 저장 후 되돌리세요.");
  expect(api.undoStructure).not.toHaveBeenCalled();
});

it("실패 후 같은 요청 ID로 재시도하고 중복 클릭은 막는다", async () => {
  let reject!: (e: Error) => void;
  vi.mocked(api.undoStructure).mockImplementationOnce(
    () =>
      new Promise((_yes, no) => {
        reject = no;
      }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  expect(
    screen.getByRole("button", { name: "마지막 분할 되돌리기" }),
  ).toBeDisabled();
  await act(async () => reject(new Error("네트워크 오류")));
  await screen.findByText("네트워크 오류");
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가 나"),
  );
  expect(vi.mocked(api.undoStructure).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.undoStructure).mock.calls[1][1].request_id,
  );
});

it("버전 충돌은 다시 읽고 서버의 차단 이유를 유지한다", async () => {
  const reload = vi.fn(async () => {});
  vi.mocked(api.undoStructure).mockRejectedValueOnce(
    new ApiError("대상 발화 변경", 409),
  );
  open(divided, reload);
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await screen.findByText("대상 발화 변경");
  expect(reload).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("전사문")).toHaveValue("가 ");
});

it("새 ID가 아닌 복원된 발화의 오래된 초안은 자동 저장하지 않는다", async () => {
  localStorage.setItem(
    "sciencetalk-v2-undo-scope-root",
    JSON.stringify({
      text: "복구할 예전 초안",
      speaker: base.speaker,
      status: base.status,
      revision: 2,
    }),
  );
  open();
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("복구할 예전 초안"),
  );
  expect(
    screen.getByText("저장본이 바뀌었습니다. 초안을 유지했습니다."),
  ).toBeInTheDocument();
  expect(api.saveRunSegment).not.toHaveBeenCalled();
});
