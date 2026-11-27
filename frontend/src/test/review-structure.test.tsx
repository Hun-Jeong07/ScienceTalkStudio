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
      splitSegment: vi.fn(),
      mergeSegments: vi.fn(),
      runHistory: vi.fn(),
      saveRunSegment: vi.fn(),
      downloadRun: vi.fn(),
    },
  };
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const scope = "firebase-owner-p-j-r";
const first: Segment = {
  id: "s1",
  text: "가🙂 나",
  original_text: "가🙂 나",
  start_ms: 0,
  end_ms: 1000,
  speaker: "화자 A",
  timestamp_source: "provider",
  candidates: [{ provider: "Cloudflare", text: "가🙂 나" }],
  agreement: "SINGLE_PROVIDER",
  revision: 2,
  status: "REVIEWED",
  reviewed_by: "owner",
  reasons: [],
};
const second: Segment = {
  ...first,
  id: "s2",
  text: "다음 발화",
  original_text: "다음 발화",
  start_ms: 1000,
  end_ms: 2000,
  revision: 1,
  speaker: "화자 B",
};
const original: Transcript = {
  id: "r",
  title: "합성.wav",
  mode: "live",
  writable: true,
  structure_revision: 0,
  segments: [first, second],
  edits: [],
};
const children: Segment[] = [
  {
    ...first,
    id: "a",
    text: "가🙂",
    end_ms: 400,
    status: "NEEDS_REVIEW",
    revision: 1,
    reviewed_by: null,
    source_segment_ids: ["s1"],
  },
  {
    ...first,
    id: "b",
    text: " 나",
    start_ms: 400,
    status: "NEEDS_REVIEW",
    revision: 1,
    reviewed_by: null,
    source_segment_ids: ["s1"],
  },
];
const splitResult: StructureResult = {
  operation_id: "op-split",
  selected_segment_id: "a",
  transcript: {
    ...original,
    structure_revision: 1,
    segments: [...children, second],
  },
};
const merged: Segment = {
  ...children[0],
  id: "m",
  text: first.text,
  end_ms: 1000,
  parent_ids: ["a", "b"],
};
const mergeResult: StructureResult = {
  operation_id: "op-merge",
  selected_segment_id: "m",
  transcript: {
    ...original,
    structure_revision: 2,
    segments: [merged, second],
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.mocked(api.splitSegment).mockResolvedValue(splitResult);
  vi.mocked(api.mergeSegments).mockResolvedValue(mergeResult);
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});
function Harness({
  data = original,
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
      draftScope={scope}
      onClose={() => {}}
      onReload={reload}
    />
  );
}
function prepareSplit() {
  fireEvent.click(screen.getByText("분할·병합"));
  fireEvent.change(screen.getByLabelText("분할 문자 위치"), {
    target: { value: "2" },
  });
  fireEvent.change(screen.getByLabelText("분할 시각(초)"), {
    target: { value: "0.4" },
  });
}

it("한글·이모지 커서를 문자 위치로 바꿔 분할하고 새 목록과 병합 결과를 표시한다", async () => {
  render(<Harness />);
  fireEvent.click(screen.getByText("분할·병합"));
  const input = screen.getByLabelText("전사문") as HTMLTextAreaElement;
  input.setSelectionRange(3, 3);
  fireEvent.click(
    screen.getByRole("button", { name: "전사문 커서 위치 사용" }),
  );
  expect(screen.getByLabelText("분할 문자 위치")).toHaveValue(2);
  fireEvent.change(screen.getByLabelText("분할 시각(초)"), {
    target: { value: "0.4" },
  });
  expect(screen.getByLabelText("분할 미리보기").textContent).toBe(first.text);
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가🙂"),
  );
  expect(api.splitSegment).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      segment_id: "s1",
      revision: 2,
      structure_revision: 0,
      text_offset: 2,
      split_ms: 400,
    }),
  );
  expect(screen.getByRole("combobox", { name: "검토 상태" })).toHaveValue(
    "NEEDS_REVIEW",
  );
  fireEvent.click(screen.getByText("분할·병합"));
  fireEvent.change(screen.getByLabelText("연결 문자"), {
    target: { value: "" },
  });
  fireEvent.click(screen.getByRole("button", { name: "다음 발화와 병합" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(first.text),
  );
  expect(api.mergeSegments).toHaveBeenCalledWith(
    context,
    expect.objectContaining({
      left_id: "a",
      right_id: "b",
      left_revision: 1,
      right_revision: 1,
      structure_revision: 1,
      separator: "",
      speaker: "화자 A",
    }),
  );
});

it("발화 경계 밖 시각·빈 조각을 막고 시간 미상에는 임의 시각을 만들지 않는다", async () => {
  const view = render(<Harness />);
  prepareSplit();
  fireEvent.change(screen.getByLabelText("분할 시각(초)"), {
    target: { value: "1" },
  });
  expect(screen.getByRole("button", { name: "두 발화로 분할" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("분할 문자 위치"), {
    target: { value: "0" },
  });
  expect(screen.getByRole("button", { name: "두 발화로 분할" })).toBeDisabled();
  view.unmount();
  render(
    <Harness
      data={{
        ...original,
        segments: [{ ...first, start_ms: null, end_ms: null }, second],
      }}
    />,
  );
  fireEvent.click(screen.getByText("분할·병합"));
  fireEvent.change(screen.getByLabelText("분할 문자 위치"), {
    target: { value: "2" },
  });
  expect(screen.queryByLabelText("분할 시각(초)")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  await waitFor(() =>
    expect(api.splitSegment).toHaveBeenCalledWith(
      context,
      expect.objectContaining({ split_ms: null }),
    ),
  );
});

it("저장 전 초안과 공유 읽기 전용에서는 구조를 변경하지 않는다", async () => {
  const view = render(<Harness />);
  prepareSplit();
  fireEvent.change(screen.getByLabelText("전사문"), {
    target: { value: "저장 전 수정" },
  });
  expect(screen.getByRole("button", { name: "두 발화로 분할" })).toBeDisabled();
  view.unmount();
  localStorage.clear();
  render(<Harness data={{ ...original, writable: false }} />);
  prepareSplit();
  expect(screen.getByRole("button", { name: "두 발화로 분할" })).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "다음 발화와 병합" }),
  ).toBeDisabled();
  expect(api.splitSegment).not.toHaveBeenCalled();
});

it("다른 발화에 남은 초안도 보호하고 API를 보내지 않는다", async () => {
  localStorage.setItem(
    `sciencetalk-v2-${scope}-s2`,
    JSON.stringify({ ...second, text: "다른 발화 초안" }),
  );
  render(<Harness />);
  prepareSplit();
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  await screen.findByText(
    "저장하지 않은 초안이 있습니다. 저장 후 분할·병합하세요.",
  );
  expect(api.splitSegment).not.toHaveBeenCalled();
});

it("네트워크 실패 뒤 같은 구성 요청을 같은 ID로 재시도한다", async () => {
  vi.mocked(api.splitSegment).mockRejectedValueOnce(new Error("네트워크 오류"));
  render(<Harness />);
  prepareSplit();
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  await screen.findByText("네트워크 오류");
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("가🙂"),
  );
  expect(vi.mocked(api.splitSegment).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.splitSegment).mock.calls[1][1].request_id,
  );
});

it("중복 클릭을 막고 구성 revision 충돌 시 저장본을 다시 읽는다", async () => {
  let reject!: (e: Error) => void;
  vi.mocked(api.splitSegment).mockImplementationOnce(
    () =>
      new Promise((_resolve, no) => {
        reject = no;
      }),
  );
  const reload = vi.fn(async () => {});
  render(<Harness reload={reload} />);
  prepareSplit();
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  expect(screen.getByRole("button", { name: "두 발화로 분할" })).toBeDisabled();
  await act(async () => reject(new ApiError("구성 충돌", 409)));
  expect(reload).toHaveBeenCalledTimes(1);
  expect(api.splitSegment).toHaveBeenCalledTimes(1);
  expect(screen.getByText("구성 충돌")).toBeInTheDocument();
});

it("발화 revision 합이 같아도 분할 후 열린 이력을 갱신한다", async () => {
  render(<Harness />);
  fireEvent.click(screen.getByText("수정 이력"));
  await waitFor(() => expect(api.runHistory).toHaveBeenCalledTimes(1));
  prepareSplit();
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  await waitFor(() => expect(api.runHistory).toHaveBeenCalledTimes(2));
});

it("다른 창에서 제외된 발화의 초안을 표시하고 새 발화에 자동 적용하지 않는다", () => {
  localStorage.setItem(`sciencetalk-v2-${scope}-corrupt`, "{");
  localStorage.setItem(
    `sciencetalk-v2-${scope}-s1`,
    JSON.stringify({
      text: "보관할 이전 초안",
      speaker: first.speaker,
      status: "NEEDS_REVIEW",
      revision: 2,
    }),
  );
  render(<Harness data={splitResult.transcript} />);
  expect(screen.getByText("목록에서 제외된 발화 초안 1개")).toBeInTheDocument();
  fireEvent.click(screen.getByText("목록에서 제외된 발화 초안 1개"));
  expect(screen.getByText("보관할 이전 초안")).toBeInTheDocument();
  expect(screen.getByLabelText("전사문")).toHaveValue("가🙂");
  expect(api.saveRunSegment).not.toHaveBeenCalled();
});

it("다른 발화를 보던 중 제외된 초안은 보관하고 현재 저장본 내보내기는 허용한다", async () => {
  let publish!: (data: Transcript) => void;
  function RemoteHarness() {
    const [data, setData] = useState(original);
    publish = setData;
    return (
      <TranscriptEditor
        transcript={data}
        setTranscript={setData}
        context={context}
        draftScope={scope}
        onClose={() => {}}
      />
    );
  }
  render(<RemoteHarness />);
  fireEvent.click(screen.getByRole("button", { name: "자동 저장 켜짐" }));
  fireEvent.change(screen.getByLabelText("전사문"), {
    target: { value: "이전 발화 초안 보관" },
  });
  fireEvent.click(screen.getByRole("button", { name: /화자 B 00:01/ }));
  act(() => publish(splitResult.transcript));
  expect(screen.getByText("목록에서 제외된 발화 초안 1개")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "TXT" }));
  await waitFor(() =>
    expect(api.downloadRun).toHaveBeenCalledWith(context, "txt"),
  );
  expect(localStorage.getItem(`sciencetalk-v2-${scope}-s1`)).toContain(
    "이전 발화 초안 보관",
  );
});
