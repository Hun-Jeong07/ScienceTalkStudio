import { createHash } from "node:crypto";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import UploadJobs, { hashFile } from "../features/uploads/UploadJobs";
import { api } from "../services/api";
import type { AudioJob, Project } from "../types";

vi.mock("../services/api", () => ({
  api: {
    jobs: vi.fn(),
    uploadJob: vi.fn(),
    uploadLimits: vi.fn(),
    createUpload: vi.fn(),
    uploadChunk: vi.fn(),
    createUploadSession: vi.fn(),
    uploadGcsChunk: vi.fn(),
    completeUpload: vi.fn(),
    cancelUpload: vi.fn(),
    archiveUploadJob: vi.fn(),
    restoreUploadJob: vi.fn(),
  },
}));
const project: Project = {
  id: "p1",
  owner_uid: "owner",
  title: "음성 연구",
  description: "",
  created_at: "",
  updated_at: "",
  revision: 1,
  archived: false,
  collaborator_uids: [],
};
const digest =
  "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
const job: AudioJob = {
  id: "j1",
  project_id: "p1",
  owner_uid: "owner",
  file_name: "sine.wav",
  size_bytes: 3,
  uploaded_bytes: 0,
  sha256: digest,
  revision: 1,
  status: "UPLOADING",
  archived: false,
  created_at: "",
  expires_at: "",
  chunk_bytes: 4 * 1024 * 1024,
  error: null,
  audio: null,
};
function fileOf(data: Uint8Array, name = "sine.wav") {
  const file = new File([data as BlobPart], name);
  Object.defineProperty(file, "slice", {
    value: (start = 0, end = data.length) => ({
      arrayBuffer: async () => data.slice(start, end).buffer,
    }),
  });
  return file;
}
beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/");
  vi.mocked(api.jobs).mockResolvedValue({ items: [] });
  vi.mocked(api.uploadLimits).mockResolvedValue({
    max_bytes: 104857600,
    max_seconds: 7200,
  });
  vi.mocked(api.createUpload).mockResolvedValue(job);
  vi.mocked(api.uploadChunk).mockResolvedValue({ ...job, uploaded_bytes: 3 });
  vi.mocked(api.createUploadSession).mockResolvedValue({
    url: "https://storage.googleapis.test/session-secret",
    chunk_bytes: 8 * 1024 * 1024,
    uploaded_bytes: 0,
  });
  vi.mocked(api.uploadGcsChunk).mockResolvedValue(3);
  vi.mocked(api.completeUpload).mockResolvedValue({
    ...job,
    uploaded_bytes: 3,
    status: "READY",
  });
  vi.mocked(api.archiveUploadJob).mockResolvedValue({ ...job, archived: true });
  vi.mocked(api.restoreUploadJob).mockResolvedValue({ ...job, archived: false });
});
afterEach(() => window.history.replaceState(null, "", "/"));

it("최근 목록에 없는 직접 이동 작업도 읽고 새로고침 뒤 유지한다", async () => {
  window.history.replaceState(null, "", "/#uploads?project=p1&job=old-job");
  const target = {
    ...job,
    id: "old-job",
    file_name: "이전-합성.wav",
    status: "FAILED" as const,
  };
  vi.mocked(api.uploadJob).mockResolvedValue(target);
  render(<UploadJobs projects={[project]} uid="owner" />);
  await screen.findByText("이전-합성.wav");
  expect(api.uploadJob).toHaveBeenCalledWith("p1", "old-job");
  fireEvent.click(screen.getByRole("button", { name: "새로고침" }));
  await waitFor(() => expect(api.uploadJob).toHaveBeenCalledTimes(2));
  expect(screen.getByText("이전-합성.wav")).toBeVisible();
});

it("다른 프로젝트로 바꾸면 이전 직접 이동 작업의 늦은 응답을 버린다", async () => {
  window.history.replaceState(null, "", "/#uploads?project=p1&job=old-job");
  let finish!: (job: AudioJob) => void;
  vi.mocked(api.uploadJob).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  render(
    <UploadJobs
      projects={[project, { ...project, id: "p2", title: "다른 연구" }]}
      uid="owner"
    />,
  );
  await waitFor(() => expect(api.uploadJob).toHaveBeenCalled());
  fireEvent.change(screen.getByLabelText("프로젝트"), {
    target: { value: "p2" },
  });
  await waitFor(() => expect(api.jobs).toHaveBeenCalledWith("p2"));
  finish({
    ...job,
    id: "old-job",
    file_name: "늦은-합성.wav",
    status: "FAILED",
  });
  await waitFor(() =>
    expect(screen.queryByText("늦은-합성.wav")).not.toBeInTheDocument(),
  );
});

it("참여 인원은 입력한 값만 새 업로드 요청에 기록한다", async () => {
  render(<UploadJobs projects={[project]} uid="owner" />);
  await waitFor(() => expect(api.jobs).toHaveBeenCalled());
  fireEvent.change(screen.getByLabelText("음성 파일"), {
    target: { files: [fileOf(new Uint8Array([97, 98, 99]))] },
  });
  fireEvent.change(screen.getByLabelText("참여 인원 (선택)"), {
    target: { value: "4" },
  });
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: /^업로드$/ }));
  await screen.findByText("전송 완료");
  expect(api.createUpload).toHaveBeenCalledWith(
    "p1",
    expect.objectContaining({
      participant_count: 4,
      consent: "authorized_non_student",
    }),
  );
  expect(screen.getByLabelText("참여 인원 (선택)")).toHaveValue(null);
});

it("다른 파일을 고르면 앞 파일의 참여 인원을 자동으로 넘기지 않는다", async () => {
  render(<UploadJobs projects={[project]} uid="owner" />);
  fireEvent.change(screen.getByLabelText("참여 인원 (선택)"), {
    target: { value: "4" },
  });
  fireEvent.change(screen.getByLabelText("음성 파일"), {
    target: { files: [fileOf(new Uint8Array([97, 98, 99]))] },
  });
  expect(screen.getByLabelText("참여 인원 (선택)")).toHaveValue(null);
  expect(api.createUpload).not.toHaveBeenCalled();
});

describe("실제 파일 업로드 UI", () => {
  it("프로젝트 목록이 늦게 와도 URL의 선택 프로젝트를 유지한다", async () => {
    window.history.replaceState(null, "", "#uploads?project=p2");
    const view = render(<UploadJobs projects={[]} uid="owner" />);
    await waitFor(() => expect(api.jobs).toHaveBeenCalledWith("p2"));
    view.rerender(
      <UploadJobs
        projects={[project, { ...project, id: "p2", title: "두 번째" }]}
        uid="owner"
      />,
    );
    await waitFor(() =>
      expect(screen.getByLabelText("프로젝트")).toHaveValue("p2"),
    );
    expect(api.jobs).not.toHaveBeenCalledWith("p1");
  });
  it("동의 후 파일을 전송하고 서버 완료 상태를 표시한다", async () => {
    render(<UploadJobs projects={[project]} uid="owner" />);
    await screen.findByText("업로드한 음성이 없습니다.");
    fireEvent.change(screen.getByLabelText("음성 파일"), {
      target: { files: [fileOf(new TextEncoder().encode("abc"))] },
    });
    expect(screen.getByRole("button", { name: /^업로드$/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: /^업로드$/ }));
    expect(await screen.findByText("업로드 완료")).toBeInTheDocument();
    expect(api.createUpload).toHaveBeenCalledWith(
      "p1",
      expect.objectContaining({
        sha256: digest,
        consent: "authorized_non_student",
        size_bytes: 3,
      }),
    );
    expect(api.uploadChunk).toHaveBeenCalledTimes(1);
    expect(api.completeUpload).toHaveBeenCalledTimes(1);
  });
  it("운영 저장소는 서버를 거치지 않고 GCS 세션으로 업로드한다", async () => {
    vi.mocked(api.createUpload).mockResolvedValue({ ...job, storage: "gcs_private" });
    render(<UploadJobs projects={[project]} uid="owner" />);
    fireEvent.change(screen.getByLabelText("음성 파일"), {
      target: { files: [fileOf(new TextEncoder().encode("abc"))] },
    });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: /^업로드$/ }));
    await screen.findByText("전송 완료");
    expect(api.createUploadSession).toHaveBeenCalledWith(
      expect.objectContaining({ storage: "gcs_private" }),
      window.location.origin,
      expect.any(AbortSignal),
    );
    expect(api.uploadGcsChunk).toHaveBeenCalledTimes(1);
    expect(api.uploadChunk).not.toHaveBeenCalled();
    expect(api.completeUpload).toHaveBeenCalled();
  });
  it("새로고침한 프로젝트의 저장 작업과 작업 ID를 복원한다", async () => {
    window.history.replaceState(null, "", "#uploads?project=p1");
    vi.mocked(api.jobs).mockResolvedValue({
      items: [
        {
          ...job,
          status: "READY",
          uploaded_bytes: 3,
          audio: {
            format: "wav",
            codec: "pcm_s16le",
            duration_seconds: 1,
            sample_rate: 16000,
            channels: 1,
          },
        },
      ],
    });
    render(
      <UploadJobs projects={[project]} uid="owner" cloudflareEnabled />,
    );
    expect(await screen.findByText("업로드 완료")).toBeInTheDocument();
    expect(screen.getByText("작업 ID: j1")).toBeInTheDocument();
    expect(
      screen.getByText("전사 전처리 도움 · 원본 듣기·발화 분석"),
    ).toBeInTheDocument();
    expect(api.createUpload).not.toHaveBeenCalled();
  });
  it("공유 사용자는 작업 조회만 할 수 있다", async () => {
    render(<UploadJobs projects={[project]} uid="member" />);
    await screen.findByText("업로드한 음성이 없습니다.");
    expect(screen.queryByLabelText("음성 파일")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "목록에서 숨기기" }),
    ).not.toBeInTheDocument();
  });
  it("소유자는 업로드 작업을 목록에서 숨기고 보관함에서 복원한다", async () => {
    const ready = {
      ...job,
      revision: 3,
      status: "READY" as const,
      uploaded_bytes: 3,
      audio: {
        format: "wav",
        codec: "pcm_s16le",
        duration_seconds: 1,
        sample_rate: 16000,
        channels: 1,
      },
    };
    const archived = { ...ready, archived: true, revision: 4 };
    vi.mocked(api.jobs).mockImplementation(async (_projectId, showArchived) => ({
      items: showArchived ? [archived] : [ready],
    }));
    vi.mocked(api.archiveUploadJob).mockResolvedValue(archived);
    vi.mocked(api.restoreUploadJob).mockResolvedValue({
      ...ready,
      archived: false,
      revision: 5,
    });

    render(<UploadJobs projects={[project]} uid="owner" />);
    await screen.findByText("sine.wav");
    fireEvent.click(
      screen.getByRole("button", { name: "목록에서 숨기기" }),
    );
    await screen.findByText("업로드한 음성이 없습니다.");
    expect(api.archiveUploadJob).toHaveBeenCalledWith(ready);

    fireEvent.click(screen.getByRole("button", { name: "보관한 작업 보기" }));
    await screen.findByText("보관됨");
    fireEvent.click(screen.getByRole("button", { name: "목록에 복원" }));
    await screen.findByText("보관한 작업이 없습니다.");
    expect(api.restoreUploadJob).toHaveBeenCalledWith(archived);
  });
  it("다른 원본 파일로 이어 올리면 서버 전송을 차단한다", async () => {
    vi.mocked(api.jobs).mockResolvedValue({ items: [job] });
    render(<UploadJobs projects={[project]} uid="owner" />);
    const input = await screen.findByLabelText("이어 올릴 원본 파일");
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.change(input, {
      target: { files: [fileOf(new TextEncoder().encode("xyz"))] },
    });
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("원래 올리던 파일"),
    );
    expect(api.uploadChunk).not.toHaveBeenCalled();
  });
  it("8MB 이상 파일을 조각으로 해시하고 취소를 반영한다", async () => {
    const data = new Uint8Array(9 * 1024 * 1024).fill(73);
    const progress = vi.fn();
    expect(
      await hashFile(fileOf(data), new AbortController().signal, progress),
    ).toBe(createHash("sha256").update(data).digest("hex"));
    expect(progress).toHaveBeenCalledTimes(3);
    const cancelled = new AbortController();
    cancelled.abort();
    await expect(
      hashFile(fileOf(data), cancelled.signal, vi.fn()),
    ).rejects.toThrow();
  });
});
