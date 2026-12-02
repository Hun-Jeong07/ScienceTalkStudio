import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import RetentionPanel from "../features/uploads/RetentionPanel";
import RetentionAdmin from "../features/admin/RetentionAdmin";
import { api } from "../services/api";
import { speechJob } from "./speech-fixture";
import {
  deletionRequest as row,
  retentionPolicy as policy,
  retentionState as state,
  retentionPreview as preview,
} from "./retention-fixture";
import type { RetentionState } from "../types/retention";
vi.mock("../services/api", () => ({
  api: {
    retentionState: vi.fn(),
    retentionPolicy: vi.fn(),
    saveRetentionPolicy: vi.fn(),
    retentionPolicyHistory: vi.fn(),
    retentionHoldHistory: vi.fn(),
    saveRetentionHold: vi.fn(),
    retentionPreview: vi.fn(),
    createDeletionRequest: vi.fn(),
    withdrawDeletionRequest: vi.fn(),
    deletionRequests: vi.fn(),
    adminDeletionRequests: vi.fn(),
    adminDeletionPreview: vi.fn(),
    decideDeletionRequest: vi.fn(),
    deletionHistory: vi.fn(),
  },
}));
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.retentionState).mockResolvedValue(state);
  vi.mocked(api.retentionPolicy).mockResolvedValue(policy);
  vi.mocked(api.retentionPreview).mockResolvedValue(preview);
  vi.mocked(api.createDeletionRequest).mockResolvedValue(row);
  vi.mocked(api.adminDeletionRequests).mockResolvedValue({
    items: [row],
    next_cursor: null,
  });
  vi.mocked(api.adminDeletionPreview).mockResolvedValue({
    ...preview,
    request_id: row.id,
    request_revision: row.revision,
  });
});
async function owner() {
  render(<RetentionPanel job={speechJob} />);
  fireEvent.click(screen.getByText("보존·삭제 요청"));
  fireEvent.click(screen.getByRole("button", { name: "보존 상태 불러오기" }));
  await screen.findByText("실제 삭제 실행은 아직 연결되지 않았습니다.");
}
async function impact() {
  fireEvent.click(screen.getByRole("checkbox", { name: "원본 음성" }));
  fireEvent.click(screen.getByRole("button", { name: "선택 자료 영향 확인" }));
  await screen.findByLabelText("자료 영향 미리보기");
}
async function admin() {
  render(<RetentionAdmin />);
  fireEvent.click(screen.getByText("보존 정책·삭제 요청"));
  fireEvent.click(screen.getByRole("button", { name: "삭제 요청 불러오기" }));
  fireEvent.click(
    await screen.findByRole("button", { name: /검토 대기 · 작업 j/ }),
  );
}
it("닫힌 보존 화면과 단순 열기는 조회하지 않는다", () => {
  render(<RetentionPanel job={speechJob} />);
  expect(api.retentionState).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("보존·삭제 요청"));
  expect(api.retentionState).not.toHaveBeenCalled();
  expect(api.retentionPreview).not.toHaveBeenCalled();
});
it("명시적 선택·영향 확인 뒤 토큰과 이유로 요청하고 실행 완료로 표시하지 않는다", async () => {
  await owner();
  expect(
    screen.getByRole("button", { name: "선택 자료 영향 확인" }),
  ).toBeDisabled();
  await impact();
  fireEvent.change(
    screen.getByRole("textbox", { name: "근거·참조 번호 (선택)" }),
    { target: { value: "CASE-TEST" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "삭제 요청 접수" }));
  await waitFor(() =>
    expect(api.createDeletionRequest).toHaveBeenCalledWith(speechJob, {
      request_id: expect.any(String),
      preview_token: preview.preview_token,
      categories: ["original_audio"],
      reason: "research_complete",
      reference: "CASE-TEST",
    }),
  );
  fireEvent.click(screen.getByText("삭제 요청 1개"));
  expect(screen.getByText("검토 대기")).toBeInTheDocument();
  expect(screen.queryByText("삭제 완료")).not.toBeInTheDocument();
});
it("선택이 바뀌면 이전 미리보기를 지우고 네트워크 실패는 같은 요청 ID로만 재시도한다", async () => {
  vi.mocked(api.createDeletionRequest).mockRejectedValueOnce(
    new Error("연결 오류"),
  );
  await owner();
  await impact();
  fireEvent.click(screen.getByRole("checkbox", { name: "ASR 원본 결과" }));
  expect(screen.queryByLabelText("자료 영향 미리보기")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "삭제 요청 접수" }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "ASR 원본 결과" }));
  fireEvent.click(screen.getByRole("button", { name: "선택 자료 영향 확인" }));
  await screen.findByLabelText("자료 영향 미리보기");
  fireEvent.click(screen.getByRole("button", { name: "삭제 요청 접수" }));
  await screen.findByText("연결 오류");
  expect(api.createDeletionRequest).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "삭제 요청 접수" }));
  await waitFor(() =>
    expect(api.createDeletionRequest).toHaveBeenCalledTimes(2),
  );
  expect(vi.mocked(api.createDeletionRequest).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.createDeletionRequest).mock.calls[1][1].request_id,
  );
});
it("보존 보호 변경과 승인 요청 철회는 이유·revision을 보내고 미리보기를 무효화한다", async () => {
  vi.mocked(api.retentionState).mockResolvedValue({
    ...state,
    items: [{ ...row, status: "APPROVED", revision: 2 }],
  });
  vi.mocked(api.saveRetentionHold).mockResolvedValue({
    revision: 1,
    active: true,
    reason: "자료 보호",
  });
  vi.mocked(api.withdrawDeletionRequest).mockResolvedValue({
    ...row,
    status: "WITHDRAWN",
    revision: 3,
  });
  await owner();
  await impact();
  fireEvent.click(screen.getByText("보존 보호 · 꺼짐"));
  fireEvent.change(screen.getByRole("textbox", { name: "보호 변경 이유" }), {
    target: { value: "자료 보호" },
  });
  fireEvent.click(screen.getByRole("button", { name: "보존 보호 켜기" }));
  await waitFor(() =>
    expect(api.saveRetentionHold).toHaveBeenCalledWith(
      speechJob,
      expect.objectContaining({
        expected_revision: 0,
        active: true,
        reason: "자료 보호",
      }),
    ),
  );
  expect(screen.queryByLabelText("자료 영향 미리보기")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("삭제 요청 1개"));
  fireEvent.change(screen.getByRole("textbox", { name: "철회 이유" }), {
    target: { value: "연구 계속" },
  });
  fireEvent.click(screen.getByRole("button", { name: "이 요청 철회" }));
  await waitFor(() =>
    expect(api.withdrawDeletionRequest).toHaveBeenCalledWith(
      expect.objectContaining({ id: "request" }),
      expect.objectContaining({
        action: "withdraw",
        expected_revision: 2,
        reason: "연구 계속",
      }),
    ),
  );
  expect(await screen.findByText("철회")).toBeInTheDocument();
});
it("다른 작업 응답과 닫힌 뒤 늦게 온 조회는 채택하지 않는다", async () => {
  vi.mocked(api.retentionState).mockResolvedValueOnce({
    ...state,
    job_id: "other",
  });
  const first = render(<RetentionPanel job={speechJob} />);
  fireEvent.click(screen.getByText("보존·삭제 요청"));
  fireEvent.click(screen.getByRole("button", { name: "보존 상태 불러오기" }));
  await screen.findByText("다른 작업의 응답입니다.");
  first.unmount();
  let finish!: (value: RetentionState) => void;
  vi.mocked(api.retentionState).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  render(<RetentionPanel job={speechJob} />);
  fireEvent.click(screen.getByText("보존·삭제 요청"));
  fireEvent.click(screen.getByRole("button", { name: "보존 상태 불러오기" }));
  const signal = vi.mocked(api.retentionState).mock.calls.at(-1)![1]!;
  fireEvent.click(screen.getByText("보존·삭제 요청"));
  await waitFor(() => expect(signal.aborted).toBe(true));
  await act(async () => finish(state));
  expect(
    screen.queryByText("실제 삭제 실행은 아직 연결되지 않았습니다."),
  ).not.toBeInTheDocument();
});
it("정책은 기본 기간을 만들지 않고 빈칸을 null로 저장하며 근거를 요구한다", async () => {
  vi.mocked(api.saveRetentionPolicy).mockResolvedValue({
    ...policy,
    revision: 1,
    policy: {
      ...policy.policy,
      days: { ...policy.policy.days, original_audio: 30 },
      authority: "TEST-IRB",
    },
  });
  render(<RetentionAdmin />);
  expect(api.retentionPolicy).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("보존 정책·삭제 요청"));
  fireEvent.click(screen.getByText("자료별 보존 기간"));
  fireEvent.click(screen.getByRole("button", { name: "보존 정책 불러오기" }));
  await screen.findByRole("button", { name: "보존 정책 저장" });
  expect(screen.getByRole("textbox", { name: "원본 음성 (일)" })).toHaveValue(
    "",
  );
  fireEvent.change(screen.getByRole("textbox", { name: "원본 음성 (일)" }), {
    target: { value: "30" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: "정책 변경 이유" }), {
    target: { value: "기관 지침 반영" },
  });
  fireEvent.click(screen.getByRole("button", { name: "보존 정책 저장" }));
  await screen.findByText("기간을 정한 연구윤리·기관 지침 근거를 입력하세요.");
  expect(api.saveRetentionPolicy).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "기간 근거" }), {
    target: { value: "TEST-IRB" },
  });
  fireEvent.click(screen.getByRole("button", { name: "보존 정책 저장" }));
  await waitFor(() =>
    expect(api.saveRetentionPolicy).toHaveBeenCalledWith(
      expect.objectContaining({
        expected_revision: 0,
        policy: {
          days: {
            original_audio: 30,
            temporary_audio: null,
            asr_original: null,
            reviewed_transcript: null,
            edit_history: null,
          },
          authority: "TEST-IRB",
          automatic_execution: false,
        },
      }),
    ),
  );
});
it("관리자는 요청 영향과 이유를 확인한 뒤 승인하고 승인과 삭제를 구분한다", async () => {
  vi.mocked(api.decideDeletionRequest).mockResolvedValue({
    ...row,
    status: "APPROVED",
    revision: 2,
  });
  await admin();
  fireEvent.change(screen.getByRole("textbox", { name: "승인·거절 이유" }), {
    target: { value: "검토 완료" },
  });
  expect(screen.getByRole("button", { name: "삭제 요청 승인" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "요청 영향 확인" }));
  await screen.findByLabelText("자료 영향 미리보기");
  fireEvent.click(screen.getByRole("button", { name: "삭제 요청 승인" }));
  await waitFor(() =>
    expect(api.decideDeletionRequest).toHaveBeenCalledWith(
      row,
      expect.objectContaining({
        expected_revision: 1,
        action: "approve",
        reason: "검토 완료",
        preview_token: preview.preview_token,
      }),
    ),
  );
  expect(
    await screen.findByRole("button", { name: /승인 · 미실행/ }),
  ).toBeInTheDocument();
});
it("보존 보호·불완전 목록·오래된 요청 응답은 승인하지 않는다", async () => {
  for (const changes of [
    { hold: { revision: 1, active: true } },
    { complete: false },
    { request_revision: 99 },
  ]) {
    const view = render(<RetentionAdmin />);
    fireEvent.click(screen.getByText("보존 정책·삭제 요청"));
    fireEvent.click(screen.getByRole("button", { name: "삭제 요청 불러오기" }));
    fireEvent.click(
      await screen.findByRole("button", { name: /검토 대기 · 작업 j/ }),
    );
    vi.mocked(api.adminDeletionPreview).mockResolvedValueOnce({
      ...preview,
      request_id: row.id,
      request_revision: 1,
      ...changes,
    });
    fireEvent.click(screen.getByRole("button", { name: "요청 영향 확인" }));
    if ("hold" in changes) await screen.findByText(/보존 보호 중/);
    else if ("complete" in changes)
      await screen.findByText(/목록 한도 또는 자료 상태/);
    else
      await screen.findByText("요청이 바뀌었습니다. 목록을 다시 불러오세요.");
    fireEvent.change(screen.getByRole("textbox", { name: "승인·거절 이유" }), {
      target: { value: "확인" },
    });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "삭제 요청 승인" }),
      ).toBeDisabled(),
    );
    view.unmount();
  }
  expect(api.decideDeletionRequest).not.toHaveBeenCalled();
});
