import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../services/api";
import {
  demoAudio,
  demoRequestId,
  startDemo,
} from "../services/demo-experience";
import DemoExperience from "../features/uploads/DemoExperience";
import type { AudioJob, TranscriptionRun } from "../types";

vi.mock("../services/api", () => ({
  api: {
    createUpload: vi.fn(),
    uploadChunk: vi.fn(),
    completeUpload: vi.fn(),
    uploadJob: vi.fn(),
    createRun: vi.fn(),
    runStatus: vi.fn(),
    createCloudflareRun: vi.fn(),
  },
}));
const job = {
  id: "j1",
  project_id: "p1",
  status: "UPLOADING",
  uploaded_bytes: 0,
  size_bytes: 1152044,
  chunk_bytes: 4194304,
} as AudioJob;
const run = {
  id: "r1",
  mode: "mock",
  status: "SUCCEEDED",
  providers: { cloudflare: { status: "SUCCEEDED" } },
} as TranscriptionRun;
const context = { project_id: "p1", job_id: "j1", run_id: "r1" };
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.createUpload).mockResolvedValue(job);
  vi.mocked(api.uploadChunk).mockResolvedValue({
    ...job,
    uploaded_bytes: job.size_bytes,
  });
  vi.mocked(api.completeUpload).mockResolvedValue({ ...job, status: "READY" });
  vi.mocked(api.createRun).mockResolvedValue(run);
});
afterEach(() => vi.useRealTimers());

it("36초 WAV와 요청 ID는 동일 자료에 안정적이며 사용자/프로젝트/용도를 분리한다", () => {
  const bytes = demoAudio();
  expect(bytes).toEqual(demoAudio());
  const view = new DataView(bytes.buffer);
  expect(new TextDecoder().decode(bytes.subarray(0, 4))).toBe("RIFF");
  expect(view.getUint32(24, true)).toBe(16000);
  expect(view.getUint32(40, true) / 32000).toBe(36);
  expect(view.getInt16(44 + 16000 * 2, true)).toBe(0);
  expect(view.getInt16(44 + 1000 * 2, true)).not.toBe(0);
  const id = demoRequestId("p1", "u1", "upload");
  expect(id).toMatch(
    /^[a-f0-9]{8}-[a-f0-9]{4}-5[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/,
  );
  expect(id).toBe(demoRequestId("p1", "u1", "upload"));
  expect(
    new Set([
      id,
      demoRequestId("p2", "u1", "upload"),
      demoRequestId("p1", "u2", "upload"),
      demoRequestId("p1", "u1", "run"),
    ]).size,
  ).toBe(4);
});

it("버튼을 누른 뒤에만 안내음을 올리고 모의 실행과 편집기를 연결한다", async () => {
  const onOpenReview = vi.fn(),
    onJob = vi.fn();
  render(
    <DemoExperience
      projectId="p1"
      uid="u1"
      onJob={onJob}
      onOpenReview={onOpenReview}
    />,
  );
  expect(api.createUpload).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "체험 시작·이어서 열기" }),
  );
  await waitFor(() => expect(onOpenReview).toHaveBeenCalledWith(context));
  expect(api.createUpload).toHaveBeenCalledWith(
    "p1",
    expect.objectContaining({
      file_name: "체험용-안내음.wav",
      consent: "authorized_non_student",
      size_bytes: 1152044,
      request_id: demoRequestId("p1", "u1", "upload"),
    }),
    expect.any(AbortSignal),
  );
  expect(api.createRun).toHaveBeenCalledWith(
    expect.objectContaining({ status: "READY" }),
    {
      request_id: demoRequestId("p1", "u1", "run"),
      scenario: "disagreement",
    },
    expect.any(AbortSignal),
  );
  expect(api.createCloudflareRun).not.toHaveBeenCalled();
  expect(onJob).toHaveBeenCalledWith(
    expect.objectContaining({ status: "READY" }),
  );
});

it("기존 업로드와 실행을 다시 열 때 전송/완료를 반복하지 않는다", async () => {
  vi.mocked(api.createUpload).mockResolvedValue({ ...job, status: "READY" });
  const progress = vi.fn();
  expect(
    await startDemo("p1", "u1", new AbortController().signal, progress),
  ).toEqual(context);
  expect(api.uploadChunk).not.toHaveBeenCalled();
  expect(api.completeUpload).not.toHaveBeenCalled();
});

it("검증과 모의 실행 상태를 기다린 뒤 완료된 같은 실행을 연다", async () => {
  vi.useFakeTimers();
  vi.mocked(api.completeUpload).mockResolvedValue({
    ...job,
    status: "VALIDATING",
  });
  vi.mocked(api.uploadJob).mockResolvedValue({ ...job, status: "READY" });
  vi.mocked(api.createRun).mockResolvedValue({ ...run, status: "QUEUED" });
  vi.mocked(api.runStatus).mockResolvedValue(run);
  const promise = startDemo("p1", "u1", new AbortController().signal, vi.fn());
  await vi.advanceTimersByTimeAsync(3000);
  expect(await promise).toEqual(context);
  expect(api.uploadJob).toHaveBeenCalledWith(
    "p1",
    "j1",
    expect.any(AbortSignal),
  );
  expect(api.runStatus).toHaveBeenCalledWith(
    expect.anything(),
    "r1",
    expect.any(AbortSignal),
  );
});

it("대기 중지 뒤 늦은 응답은 편집기를 열거나 다음 전송을 하지 않는다", async () => {
  let finish!: (value: AudioJob) => void;
  vi.mocked(api.createUpload).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const open = vi.fn();
  render(
    <DemoExperience
      projectId="p1"
      uid="u1"
      onJob={vi.fn()}
      onOpenReview={open}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "체험 시작·이어서 열기" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "대기 중지" }));
  await act(async () => finish(job));
  expect(open).not.toHaveBeenCalled();
  expect(api.uploadChunk).not.toHaveBeenCalled();
  expect(screen.getByRole("status")).toHaveTextContent("다시 열면 이어집니다");
});

it("프로젝트를 벗어나면 진행 신호를 중지하고 늦은 상태를 버린다", async () => {
  let finish!: (value: AudioJob) => void;
  vi.mocked(api.createUpload).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const open = vi.fn(),
    update = vi.fn();
  const view = render(
    <DemoExperience
      projectId="p1"
      uid="u1"
      onJob={update}
      onOpenReview={open}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "체험 시작·이어서 열기" }),
  );
  const signal = vi.mocked(api.createUpload).mock.calls[0][2];
  view.unmount();
  expect(signal?.aborted).toBe(true);
  await act(async () => finish({ ...job, status: "READY" }));
  expect(open).not.toHaveBeenCalled();
  expect(update).not.toHaveBeenCalled();
});

it("실패는 표시하고 자동으로 새 작업을 만들지 않는다", async () => {
  vi.mocked(api.createUpload).mockRejectedValue(new Error("저장소 연결 실패"));
  render(
    <DemoExperience
      projectId="p1"
      uid="u1"
      onJob={vi.fn()}
      onOpenReview={vi.fn()}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "체험 시작·이어서 열기" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "저장소 연결 실패",
  );
  expect(api.createUpload).toHaveBeenCalledTimes(1);
  expect(api.createRun).not.toHaveBeenCalled();
});

it("FAILED/실제 실행 응답을 모의 성공으로 열지 않는다", async () => {
  vi.mocked(api.createUpload).mockResolvedValue({
    ...job,
    status: "FAILED",
    error: "검증 실패",
  });
  await expect(
    startDemo("p1", "u1", new AbortController().signal, vi.fn()),
  ).rejects.toThrow("검증 실패");
  expect(api.createRun).not.toHaveBeenCalled();
  vi.mocked(api.createUpload).mockResolvedValue({ ...job, status: "READY" });
  vi.mocked(api.createRun).mockResolvedValue({ ...run, mode: "live" });
  await expect(
    startDemo("p1", "u1", new AbortController().signal, vi.fn()),
  ).rejects.toThrow("합성 결과 준비");
});
