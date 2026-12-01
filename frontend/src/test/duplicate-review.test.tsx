import { useState } from "react";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import DuplicateReviewPanel from "../components/DuplicateReviewPanel";
import TranscriptEditor from "../components/TranscriptEditor";
import { api } from "../services/api";
import {
  duplicateTranscript as transcript,
  duplicateReport as report,
  duplicateContext as context,
  duplicateAfter,
  duplicateExcluded,
} from "./duplicate-fixture";
import type { DuplicateReport, Transcript } from "../types";
const player = vi.hoisted(() => ({ playRange: vi.fn(), stop: vi.fn() }));
vi.mock("../components/OriginalAudio", async () => {
  const { forwardRef, useImperativeHandle } = await import("react");
  return {
    default: forwardRef(function Player(_props, ref) {
      useImperativeHandle(ref, () => player);
      return <span>보호된 원음 재생기</span>;
    }),
  };
});
vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/api")>();
  return {
    ApiError: actual.ApiError,
    api: {
      duplicateCandidates: vi.fn(),
      resolveDuplicate: vi.fn(),
      restoreDuplicate: vi.fn(),
      runHistory: vi.fn(),
      saveRunSegment: vi.fn(),
    },
  };
});
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.mocked(api.duplicateCandidates).mockResolvedValue(report);
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});
function props(data = transcript) {
  return {
    context,
    transcript: data,
    disabled: false,
    onPlay: vi.fn(),
    onResolve: vi.fn().mockResolvedValue(undefined),
    onRestore: vi.fn().mockResolvedValue(undefined),
  };
}
async function load() {
  fireEvent.click(screen.getByText("경계 중복 검토"));
  fireEvent.click(screen.getByRole("button", { name: "중복 후보 불러오기" }));
  await screen.findByText(/후보 1개/);
}
async function select() {
  await load();
  fireEvent.click(screen.getByRole("button", { name: /候補|후보 1 ·/ }));
}
it("열기만으로 조회·재생·저장하지 않고 후보를 명시적으로 조회한다", async () => {
  const p = props();
  render(<DuplicateReviewPanel {...p} />);
  expect(api.duplicateCandidates).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("경계 중복 검토"));
  expect(api.duplicateCandidates).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "중복 후보 불러오기" }));
  await screen.findByText(/후보 1개/);
  expect(api.duplicateCandidates).toHaveBeenCalledWith(
    context,
    expect.any(AbortSignal),
  );
  expect(p.onResolve).not.toHaveBeenCalled();
  expect(p.onPlay).not.toHaveBeenCalled();
});
it("앞뒤/경계 듣기와 양쪽 제외 후 문구를 보여주고 선택·확인 후에만 저장한다", async () => {
  const p = props();
  render(<DuplicateReviewPanel {...p} />);
  await select();
  for (const name of ["앞 발화 듣기", "뒤 발화 듣기", "경계 함께 듣기"])
    fireEvent.click(screen.getByRole("button", { name }));
  expect(p.onPlay.mock.calls).toEqual([
    [{ start_ms: 27300, end_ms: 27500 }],
    [{ start_ms: 27300, end_ms: 27500 }],
    [{ start_ms: 26300, end_ms: 28500 }],
  ]);
  const save = screen.getByRole("button", { name: "선택한 중복 제외 저장" });
  expect(save).toBeDisabled();
  expect(screen.getByLabelText("제외 후 발화").textContent).toBe(" 뒤 설명");
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.change(screen.getByRole("combobox", { name: "중복을 뺄 쪽" }), {
    target: { value: "left" },
  });
  expect(save).toBeDisabled();
  expect(screen.getByLabelText("제외 후 발화").textContent).toBe("앞 설명 ");
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(save);
  await waitFor(() =>
    expect(p.onResolve).toHaveBeenCalledWith({
      structure_revision: 0,
      result_sha256: "result",
      candidate_id: "candidate",
      remove_from: "left",
      left_revision: 1,
      right_revision: 1,
    }),
  );
});
it("완전 중복은 남는 발화가 없음을 미리 알리고 읽기 공유는 저장을 제공하지 않는다", async () => {
  vi.mocked(api.duplicateCandidates).mockResolvedValue({
    ...report,
    items: [{ ...report.items[0], left_after_text: "", right_after_text: "" }],
  });
  const p = props();
  const view = render(<DuplicateReviewPanel {...p} />);
  await select();
  expect(
    screen.getByText("선택한 발화를 검토본에서 제외합니다."),
  ).toBeInTheDocument();
  view.rerender(
    <DuplicateReviewPanel {...p} onResolve={undefined} onRestore={undefined} />,
  );
  expect(
    screen.queryByRole("button", { name: "선택한 중복 제외 저장" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "앞 발화 듣기" })).toBeEnabled();
});
it("다른 원본·구성·발화 버전의 응답은 채택하지 않는다", async () => {
  for (const changed of [
    { result_sha256: "other" },
    { source_sha256: "other" },
    { structure_revision: 2 },
    { segment_revisions: { left: 2, right: 1 } },
  ]) {
    vi.mocked(api.duplicateCandidates).mockResolvedValueOnce({
      ...report,
      ...changed,
    });
    const view = render(<DuplicateReviewPanel {...props()} />);
    fireEvent.click(screen.getByText("경계 중복 검토"));
    fireEvent.click(screen.getByRole("button", { name: "중복 후보 불러오기" }));
    await screen.findByRole("alert");
    expect(
      screen.queryByRole("button", { name: /후보 1 ·/ }),
    ).not.toBeInTheDocument();
    view.unmount();
  }
});
it("초안·다른 작업으로 비활성화하면 조회를 취소하고 늦은 응답을 버린다", async () => {
  let finish!: (v: DuplicateReport) => void;
  vi.mocked(api.duplicateCandidates).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const p = props();
  const view = render(<DuplicateReviewPanel {...p} />);
  fireEvent.click(screen.getByText("경계 중복 검토"));
  fireEvent.click(screen.getByRole("button", { name: "중복 후보 불러오기" }));
  const signal = vi.mocked(api.duplicateCandidates).mock.calls[0][1]!;
  view.rerender(<DuplicateReviewPanel {...p} disabled />);
  expect(signal.aborted).toBe(true);
  await act(async () => finish(report));
  expect(screen.queryByText(/후보 1개/)).not.toBeInTheDocument();
});
it("제외 목록의 이전/남은 발화를 듣고 선택 복원하며 차단된 항목을 저장하지 않는다", async () => {
  vi.mocked(api.duplicateCandidates).mockResolvedValue(duplicateExcluded);
  const p = props(duplicateAfter);
  const view = render(<DuplicateReviewPanel {...p} />);
  await load();
  fireEvent.click(screen.getByText("제외한 중복 1개"));
  expect(screen.getByText("현재 남은 발화")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "제외 전 발화 듣기" }));
  fireEvent.click(screen.getByRole("button", { name: "이 중복 처리 복원" }));
  await waitFor(() =>
    expect(p.onRestore).toHaveBeenCalledWith({
      structure_revision: 1,
      result_sha256: "result",
      segment_id: "right",
      revision: 2,
      exclusion_event_id: "exclusion",
      segment_revisions: { left: 1, replacement: 1 },
    }),
  );
  view.unmount();
  vi.mocked(api.duplicateCandidates).mockResolvedValue({
    ...duplicateExcluded,
    excluded: [
      {
        ...duplicateExcluded.excluded[0],
        can_restore: false,
        blocked_reason: "이후 수정됨",
      },
    ],
  });
  render(<DuplicateReviewPanel {...props(duplicateAfter)} />);
  await load();
  fireEvent.click(screen.getByText("제외한 중복 1개"));
  expect(
    screen.getByRole("button", { name: "이 중복 처리 복원" }),
  ).toBeDisabled();
});
it("저장 오류는 자동 재시도하지 않고 확인한 미리보기를 남긴다", async () => {
  const p = props();
  p.onResolve.mockRejectedValue(new Error("발화 충돌"));
  render(<DuplicateReviewPanel {...p} />);
  await select();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(
    screen.getByRole("button", { name: "선택한 중복 제외 저장" }),
  );
  await screen.findByText("발화 충돌");
  expect(p.onResolve).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("제외 후 발화")).toBeInTheDocument();
});
function Harness({ data = transcript }: { data?: Transcript }) {
  const [value, setValue] = useState(data);
  return (
    <TranscriptEditor
      context={context}
      transcript={value}
      setTranscript={setValue}
      draftScope="duplicate-editor"
      onClose={() => {}}
    />
  );
}
it("편집기의 공통 저장 경로·원음 재생·되돌리기 상태와 연결한다", async () => {
  vi.mocked(api.resolveDuplicate).mockResolvedValue({
    transcript: duplicateAfter,
    selected_segment_id: "replacement",
    operation_id: "op",
  });
  render(<Harness />);
  await select();
  fireEvent.click(screen.getByRole("button", { name: "경계 함께 듣기" }));
  expect(player.playRange).toHaveBeenCalledWith({
    start_ms: 26300,
    end_ms: 28500,
  });
  const panel = screen.getByLabelText("중복 검토 미리보기");
  fireEvent.click(within(panel).getByRole("checkbox"));
  fireEvent.click(
    screen.getByRole("button", { name: "선택한 중복 제외 저장" }),
  );
  await waitFor(() =>
    expect(api.resolveDuplicate).toHaveBeenCalledWith(
      context,
      expect.objectContaining({
        candidate_id: "candidate",
        remove_from: "right",
        request_id: expect.any(String),
      }),
    ),
  );
  expect(
    await screen.findByText("경계 중복 처리 되돌리기"),
  ).toBeInTheDocument();
  expect(player.stop).toHaveBeenCalled();
});

it("선택하지 않은 발화의 로컬 초안도 공통 저장 검사에서 보호한다", async () => {
  localStorage.setItem(
    "sciencetalk-v2-duplicate-editor-right",
    JSON.stringify({
      revision: 1,
      text: "미저장 초안",
      speaker: "right",
      status: "NEEDS_REVIEW",
    }),
  );
  render(<Harness />);
  await select();
  const panel = screen.getByLabelText("중복 검토 미리보기");
  fireEvent.click(within(panel).getByRole("checkbox"));
  fireEvent.click(
    screen.getByRole("button", { name: "선택한 중복 제외 저장" }),
  );
  await screen.findByText(
    "저장하지 않은 초안이 있습니다. 저장 후 중복을 검토하세요.",
  );
  expect(api.resolveDuplicate).not.toHaveBeenCalled();
  expect(
    localStorage.getItem("sciencetalk-v2-duplicate-editor-right"),
  ).toContain("미저장 초안");
});
