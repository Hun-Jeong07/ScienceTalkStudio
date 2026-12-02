import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import SnapshotPanel from "../components/SnapshotPanel";
import TranscriptEditor from "../components/TranscriptEditor";
import RunReview from "../features/uploads/RunReview";
import { api } from "../services/api";
import type { Transcript } from "../types";
import type { SnapshotRow, SnapshotView } from "../types/snapshots";
vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/api")>();
  return {
    ApiError: actual.ApiError,
    api: {
      snapshots: vi.fn(),
      snapshot: vi.fn(),
      snapshotHistory: vi.fn(),
      createSnapshot: vi.fn(),
      resumeSnapshot: vi.fn(),
      cancelSnapshot: vi.fn(),
      downloadSnapshot: vi.fn(),
      runHistory: vi.fn(),
      runTranscript: vi.fn(),
    },
  };
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
const transcript: Transcript = {
  id: "r",
  mode: "live",
  title: "synthetic.wav",
  writable: true,
  structure_revision: 0,
  source: {
    provider: "cloudflare",
    model: "test",
    source_sha256: "a".repeat(64),
    result_sha256: "b".repeat(64),
  },
  segments: [
    {
      id: "s1",
      text: "합성 검토문",
      original_text: "합성 원문",
      speaker: "A",
      status: "REVIEWED",
      reviewed_by: "owner",
      revision: 2,
      start_ms: 0,
      end_ms: 1000,
      timestamp_source: "provider",
      agreement: "SINGLE_PROVIDER",
      candidates: [],
      reasons: [],
    },
  ],
  edits: [],
};
const row: SnapshotRow = {
  ...context,
  id: "snapshot1",
  label: "확정본",
  state: "READY",
  revision: 2,
  captured_at: "2026-12-02T00:00:00Z",
  segment_count: 1,
  history_count: 1,
  transcript_sha256: "c".repeat(64),
  history_sha256: "d".repeat(64),
  read_only: true,
  contains_normalized_asr_references: true,
  can_resume: false,
};
const view: SnapshotView = {
  manifest: row,
  transcript: {
    ...transcript,
    writable: false,
    snapshot: { id: row.id, captured_at: row.captured_at, read_only: true },
    export_scope: "immutable_reviewed_snapshot",
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  vi.mocked(api.snapshots).mockResolvedValue({
    items: [row],
    can_create: true,
    next_cursor: null,
  });
  vi.mocked(api.snapshot).mockResolvedValue(view);
  vi.mocked(api.createSnapshot).mockResolvedValue(row);
  vi.mocked(api.runHistory).mockResolvedValue({ items: [], next_offset: null });
});
async function load() {
  fireEvent.click(screen.getByText("검토본 보존"));
  fireEvent.click(screen.getByRole("button", { name: "보존본 불러오기" }));
  await screen.findByRole("button", { name: "보존본 보기" });
}
it("단순 열기는 조회하지 않고 보존본은 읽기 전용으로 본다", async () => {
  render(<SnapshotPanel context={context} />);
  expect(api.snapshots).not.toHaveBeenCalled();
  await load();
  fireEvent.click(screen.getByRole("button", { name: "보존본 보기" }));
  const saved = await screen.findByRole("region", { name: "보존된 검토본" });
  expect(within(saved).getByText("합성 검토문")).toBeInTheDocument();
  expect(within(saved).queryByRole("textbox")).toBeNull();
  expect(api.runTranscript).not.toHaveBeenCalled();
  fireEvent.click(
    within(saved).getByRole("button", { name: "전사문·이력 ZIP" }),
  );
  await waitFor(() =>
    expect(api.downloadSnapshot).toHaveBeenCalledWith(
      context,
      "snapshot1",
      "zip",
      expect.any(AbortSignal),
    ),
  );
});
it("생성 실패를 다시 시도해도 같은 요청 ID와 저장 버전을 보낸다", async () => {
  const create = vi
    .fn()
    .mockRejectedValueOnce(new Error("연결 끊김"))
    .mockResolvedValue(row);
  render(
    <SnapshotPanel
      context={context}
      transcript={transcript}
      onCreate={create}
    />,
  );
  await load();
  fireEvent.change(screen.getByLabelText("보존본 이름"), {
    target: { value: "합성 보존" },
  });
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 보존" }));
  await screen.findByText("연결 끊김");
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 보존" }));
  await waitFor(() => expect(create).toHaveBeenCalledTimes(2));
  expect(create.mock.calls[0][0]).toEqual(create.mock.calls[1][0]);
  expect(create.mock.calls[0][0]).toMatchObject({
    label: "합성 보존",
    segment_revisions: { s1: 2 },
    structure_revision: 0,
    result_sha256: "b".repeat(64),
  });
});
it("미검토 발화와 비활성 저장 상태에서는 보존을 막는다", async () => {
  render(
    <SnapshotPanel
      context={context}
      transcript={{
        ...transcript,
        segments: [{ ...transcript.segments[0], status: "NEEDS_REVIEW" }],
      }}
      onCreate={api.createSnapshot.bind(null, context)}
    />,
  );
  await load();
  expect(
    screen.getByRole("button", { name: "검토 완료본 보존" }),
  ).toBeDisabled();
  expect(api.createSnapshot).not.toHaveBeenCalled();
});
it("보존 준비를 재개하거나 취소하며 현재 revision을 사용한다", async () => {
  vi.mocked(api.snapshots).mockResolvedValue({
    items: [{ ...row, state: "PREPARING", revision: 1, can_resume: true }],
    can_create: true,
    next_cursor: null,
  });
  vi.mocked(api.resumeSnapshot).mockRejectedValue(
    new Error("저장본이 바뀌었습니다"),
  );
  vi.mocked(api.cancelSnapshot).mockResolvedValue({
    ...row,
    state: "CANCELLED",
    can_resume: false,
  });
  render(<SnapshotPanel context={context} />);
  fireEvent.click(screen.getByText("검토본 보존"));
  fireEvent.click(screen.getByRole("button", { name: "보존본 불러오기" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "보존 준비 재개" }),
  );
  await screen.findByText("저장본이 바뀌었습니다");
  fireEvent.click(screen.getByRole("button", { name: "보존 준비 취소" }));
  await waitFor(() =>
    expect(api.cancelSnapshot).toHaveBeenCalledWith(context, row.id, 1),
  );
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "보존 준비 재개" })).toBeNull(),
  );
});
it("선택되지 않은 발화의 로컬 초안도 생성 전에 검사한다", async () => {
  const second = { ...transcript.segments[0], id: "s2" };
  localStorage.setItem(
    "sciencetalk-v2-test-s2",
    JSON.stringify({ ...second, text: "저장 전 초안" }),
  );
  render(
    <TranscriptEditor
      transcript={{ ...transcript, segments: [transcript.segments[0], second] }}
      context={context}
      draftScope="test"
      setTranscript={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  await load();
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 보존" }));
  await screen.findByText("저장하지 않은 초안이 있습니다. 저장 후 보존하세요.");
  expect(api.createSnapshot).not.toHaveBeenCalled();
});
it("원본 ASR을 불러오지 못해도 보존본 목록과 열기를 제공한다", async () => {
  vi.mocked(api.runTranscript).mockRejectedValue(new Error("원본 없음"));
  render(
    <RunReview
      context={context}
      uid="owner"
      authMode="mock"
      onClose={vi.fn()}
    />,
  );
  await screen.findByText("원본 없음");
  await load();
  fireEvent.click(screen.getByRole("button", { name: "보존본 보기" }));
  expect(
    await screen.findByRole("region", { name: "보존된 검토본" }),
  ).toBeInTheDocument();
  expect(api.createSnapshot).not.toHaveBeenCalled();
});

it("다른 보존본을 열면 이전 다운로드 링크를 비우고 URL을 정리한다", async () => {
  const previous = URL.revokeObjectURL,
    revoke = vi.fn();
  URL.revokeObjectURL = revoke;
  vi.mocked(api.downloadSnapshot).mockResolvedValue({
    url: "blob:snapshot-test",
    filename: "snapshot.zip",
  });
  const harness = render(<SnapshotPanel context={context} />);
  try {
    await load();
    fireEvent.click(screen.getByRole("button", { name: "보존본 보기" }));
    await screen.findByRole("region", { name: "보존된 검토본" });
    fireEvent.click(screen.getByRole("button", { name: "전사문·이력 ZIP" }));
    await screen.findByRole("link", { name: "다운로드 파일 다시 열기" });
    vi.mocked(api.snapshot).mockResolvedValue({
      ...view,
      manifest: { ...row, id: "snapshot2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "보존본 보기" }));
    await waitFor(() =>
      expect(
        screen.queryByRole("link", { name: "다운로드 파일 다시 열기" }),
      ).toBeNull(),
    );
    expect(revoke).toHaveBeenCalledWith("blob:snapshot-test");
  } finally {
    harness.unmount();
    URL.revokeObjectURL = previous;
  }
});
