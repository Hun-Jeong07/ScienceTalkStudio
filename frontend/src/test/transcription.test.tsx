import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TranscriptionPanel from "../features/uploads/TranscriptionPanel";
import { api } from "../services/api";
import type { AudioJob, RunProviderState, TranscriptionRun } from "../types";

vi.mock("../services/api", () => ({
  api: {
    runs: vi.fn(),
    createRun: vi.fn(),
    runResult: vi.fn(),
    cancelRun: vi.fn(),
  },
}));
const state: RunProviderState = {
  status: "SUCCEEDED",
  inherited: false,
  attempts: 1,
  result_run_id: "run1",
  result_sha256: "hash",
  error_code: null,
};
const run: TranscriptionRun = {
  id: "run1",
  project_id: "p1",
  job_id: "j1",
  scenario: "success",
  status: "SUCCEEDED",
  mode: "mock",
  audio_processed: false,
  external_asr_calls: 0,
  provider_charge_krw: 0,
  cancel_requested: false,
  created_at: "2026-11-25T01:00:00Z",
  providers: { cloudflare: state, google: state, openrouter: state },
};
const job = { id: "j1", project_id: "p1" } as AudioJob;
beforeEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/");
  vi.mocked(api.runs).mockResolvedValue({ items: [run] });
  vi.mocked(api.createRun).mockResolvedValue(run);
  vi.mocked(api.runResult).mockResolvedValue({
    mode: "mock",
    audio_processed: false,
    raw: { text: "어, 아니야. 3 kg이야." },
    transcript: {
      provider: "cloudflare",
      model: "synthetic-fixture-v1",
      mode: "mock",
      text: "어, 아니야. 3 kg이야.",
      segments: [],
    },
  });
});

describe("모의 전사 실행과 결과", () => {
  it("열기 전에는 조회하지 않고 모의 결과임을 명시한다", async () => {
    render(<TranscriptionPanel job={job} writable />);
    expect(api.runs).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "모의 전사·결과" }));
    expect(
      await screen.findByText("합성 전사문 · 실제 음성 인식 결과 아님"),
    ).toBeInTheDocument();
    expect(screen.getByText("어, 아니야. 3 kg이야.")).toBeInTheDocument();
    expect(screen.getByText("외부 ASR 호출 0회")).toBeInTheDocument();
  });
  it("불일치 시나리오를 명시해 새 실행을 접수한다", async () => {
    vi.mocked(api.runs).mockResolvedValue({ items: [] });
    render(<TranscriptionPanel job={job} writable />);
    fireEvent.click(screen.getByRole("button", { name: "모의 전사·결과" }));
    await waitFor(() =>
      expect(
        screen.queryByText("모의 실행 불러오는 중…"),
      ).not.toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: /^모의 실행$/ }));
    await waitFor(() =>
      expect(api.createRun).toHaveBeenCalledWith(
        job,
        expect.objectContaining({
          scenario: "disagreement",
          request_id: expect.any(String),
        }),
      ),
    );
  });
  it("부분 실패는 성공 결과를 유지하며 실패만 재시도한다", async () => {
    vi.mocked(api.runs).mockResolvedValue({
      items: [
        {
          ...run,
          status: "PARTIAL",
          providers: {
            ...run.providers,
            google: {
              ...state,
              status: "FAILED",
              error_code: "SIMULATED_FAILURE",
            },
          },
        },
      ],
    });
    render(<TranscriptionPanel job={job} writable />);
    fireEvent.click(screen.getByRole("button", { name: "모의 전사·결과" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "실패 제공자만 모의 재시도" }),
    );
    await waitFor(() =>
      expect(api.createRun).toHaveBeenCalledWith(
        job,
        expect.objectContaining({ retry_of: "run1", scenario: "success" }),
      ),
    );
  });
  it("URL의 실행을 복원하고 공유 사용자에게 실행 버튼을 숨긴다", async () => {
    window.history.replaceState(
      null,
      "",
      "#uploads?project=p1&job=j1&run=run1",
    );
    render(<TranscriptionPanel job={job} writable={false} />);
    expect(
      await screen.findByText("합성 전사문 · 실제 음성 인식 결과 아님"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^모의 실행$/ }),
    ).not.toBeInTheDocument();
    expect(api.createRun).not.toHaveBeenCalled();
  });
  it("미확정 제공자는 자동 재시도하지 않는다", async () => {
    vi.mocked(api.runs).mockResolvedValue({
      items: [
        {
          ...run,
          status: "PARTIAL",
          providers: {
            ...run.providers,
            google: {
              ...state,
              status: "UNKNOWN",
              error_code: "SIMULATED_TIMEOUT",
            },
          },
        },
      ],
    });
    render(<TranscriptionPanel job={job} writable />);
    fireEvent.click(screen.getByRole("button", { name: "모의 전사·결과" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Google STT V2 · 미확정" }),
    );
    expect(
      await screen.findByText(/자동 재호출하지 않습니다/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "실패 제공자만 모의 재시도" }),
    ).not.toBeInTheDocument();
  });
});
