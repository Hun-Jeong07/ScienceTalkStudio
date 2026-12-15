import { usageEstimate } from "./operations-fixture";
import type { ASRPlan } from "../types";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TranscriptionPanel from "../features/uploads/TranscriptionPanel";
import { api } from "../services/api";
import type { AudioJob, RunProviderState, TranscriptionRun } from "../types";

vi.mock("../services/api", () => ({
  api: {
    runs: vi.fn(),
    runStatus: vi.fn(),
    createRun: vi.fn(),
    runResult: vi.fn(),
    compareRun: vi.fn(),
    cancelRun: vi.fn(),
    createCloudflareRun: vi.fn(),
    createMultiRun: vi.fn(),
    cloudflareEstimate: vi.fn(),
    speechActivity: vi.fn(),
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
afterEach(() => vi.unstubAllEnvs());

describe("모의 전사 실행과 결과", () => {
  it("최근 20개 이력 밖의 직접 이동 실행을 유지하고 다시 불러온다", async () => {
    window.history.replaceState(
      null,
      "",
      "/#uploads?project=p1&job=j1&run=older-run",
    );
    vi.mocked(api.runs).mockResolvedValue({ items: [] });
    vi.mocked(api.runStatus).mockResolvedValue({ ...run, id: "older-run" });
    const onOpenReview = vi.fn();
    render(
      <TranscriptionPanel job={job} writable onOpenReview={onOpenReview} />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "편집기에서 열기" }),
    );
    expect(onOpenReview).toHaveBeenCalledWith({
      project_id: "p1",
      job_id: "j1",
      run_id: "older-run",
    });
    fireEvent.click(screen.getByRole("button", { name: "이력 새로고침" }));
    await waitFor(() => expect(api.runStatus).toHaveBeenCalledTimes(2));
    expect(
      screen.getByRole("button", { name: "편집기에서 열기" }),
    ).toBeVisible();
  });
  it("완료된 모의 실행도 같은 프로젝트의 저장 편집기로 연다", async () => {
    const onOpenReview = vi.fn();
    render(
      <TranscriptionPanel job={job} writable onOpenReview={onOpenReview} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "모의 전사·결과" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "편집기에서 열기" }),
    );
    expect(onOpenReview).toHaveBeenCalledWith({
      project_id: "p1",
      job_id: "j1",
      run_id: "run1",
    });
    expect(api.createMultiRun).not.toHaveBeenCalled();
  });
  it("완료된 실제 실행을 올바른 편집기 범위로 연다", async () => {
    vi.mocked(api.runs).mockResolvedValue({
      items: [{ ...run, mode: "live", scenario: null }],
    });
    const onOpenReview = vi.fn();
    render(
      <TranscriptionPanel
        job={job}
        writable
        cloudflareEnabled
        onOpenReview={onOpenReview}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "전사·결과" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "편집기에서 열기" }),
    );
    expect(onOpenReview).toHaveBeenCalledWith({
      project_id: "p1",
      job_id: "j1",
      run_id: "run1",
    });
    expect(api.createMultiRun).not.toHaveBeenCalled();
  });
  it("실제 전사는 외부 전송 확인 후에만 접수한다", async () => {
    vi.mocked(api.runs).mockResolvedValue({ items: [] });
    vi.mocked(api.createMultiRun).mockResolvedValue({
      ...run,
      mode: "live",
      scenario: null,
      status: "QUEUED",
    });
    render(<TranscriptionPanel job={job} writable cloudflareEnabled />);
    fireEvent.click(screen.getByRole("button", { name: "전사·결과" }));
    const button = await screen.findByRole("button", {
      name: "3개 ASR 실제 전사",
    });
    expect(button).toBeDisabled();
    fireEvent.click(
      screen.getByRole("checkbox", {
        name: "학생 녹음이 아닌 이 음성을 Cloudflare·Google·OpenRouter로 보내 전사합니다.",
      }),
    );
    fireEvent.click(button);
    await waitFor(() =>
      expect(api.createMultiRun).toHaveBeenCalledWith(
        job,
        expect.any(String),
      ),
    );
    expect(api.createRun).not.toHaveBeenCalled();
  });
  it("실제 결과를 합성 문구 없이 구분하고 자동 모의 재시도를 제공하지 않는다", async () => {
    vi.mocked(api.runs).mockResolvedValue({
      items: [
        {
          ...run,
          mode: "live",
          scenario: null,
          audio_processed: true,
          external_asr_calls: 1,
        },
      ],
    });
    vi.mocked(api.runResult).mockResolvedValue({
      mode: "live",
      audio_processed: true,
      raw: { result: { text: "실제 API 응답" } },
      transcript: {
        provider: "cloudflare",
        model: "whisper",
        mode: "live",
        text: "실제 API 응답",
        segments: [],
      },
    });
    render(<TranscriptionPanel job={job} writable cloudflareEnabled />);
    fireEvent.click(screen.getByRole("button", { name: "전사·결과" }));
    expect(
      await screen.findByText("Cloudflare Whisper 실제 전사 · 검토 필요"),
    ).toBeInTheDocument();
    expect(screen.getByText("외부 ASR 전송 시도 1회")).toBeInTheDocument();
    expect(
      screen.queryByText("합성 전사문 · 실제 음성 인식 결과 아님"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "실패 제공자만 모의 재시도" }),
    ).not.toBeInTheDocument();
  });
  it("실제 전사 진행률은 세 제공자의 완료 조각을 전체 100% 기준으로 합산한다", async () => {
    const progressRun: TranscriptionRun = {
      ...run,
      mode: "live",
      scenario: null,
      status: "RUNNING",
      providers: {
        cloudflare: {
          ...state,
          status: "SUCCEEDED",
          completed_chunks: 2,
          total_chunks: 2,
        },
        google: {
          ...state,
          status: "RUNNING",
          completed_chunks: 1,
          total_chunks: 2,
        },
        openrouter: {
          ...state,
          status: "PENDING",
          completed_chunks: 0,
          total_chunks: 2,
        },
      },
    };
    vi.mocked(api.runs).mockResolvedValue({ items: [progressRun] });
    render(<TranscriptionPanel job={job} writable cloudflareEnabled />);
    fireEvent.click(screen.getByRole("button", { name: "전사·결과" }));

    expect(
      await screen.findByRole("progressbar", { name: "전체 전사 진행률" }),
    ).toHaveAttribute("value", "50");
    expect(screen.getByText("50% · ASR 조각 3 / 6")).toBeInTheDocument();
  });
  it("부분 성공이면 Cloudflare 결과를 편집하고 성공한 제공자 결과를 비교한다", async () => {
    vi.stubEnv("VITE_AUTH_MODE", "firebase");
    const partialRun: TranscriptionRun = {
      ...run,
      mode: "live",
      scenario: null,
      status: "PARTIAL",
      providers: {
        cloudflare: { ...state, status: "SUCCEEDED" },
        google: { ...state, status: "SUCCEEDED" },
        openrouter: {
          ...state,
          status: "FAILED",
          result_run_id: null,
          result_sha256: null,
          error_code: "REQUEST_REJECTED",
        },
      },
    };
    vi.mocked(api.runs).mockResolvedValue({ items: [partialRun] });
    const onOpenReview = vi.fn();
    render(
      <TranscriptionPanel
        job={job}
        writable
        cloudflareEnabled
        onOpenReview={onOpenReview}
      />,
    );

    expect(await screen.findByText(/일부 제공자만 완료되었습니다.*Cloudflare Whisper.*완료된 다른 결과를 후보로 함께 표시/)).toBeInTheDocument();
    expect(screen.getByText("OpenRouter Qwen · 실패")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "성공 결과 편집" }));
    expect(onOpenReview).toHaveBeenCalledWith({
      project_id: "p1",
      job_id: "j1",
      run_id: "run1",
    });

    fireEvent.click(screen.getByRole("button", { name: "결과 비교" }));
    await waitFor(() =>
      expect(api.compareRun).toHaveBeenCalledWith(
        { project_id: "p1", job_id: "j1", run_id: "run1" },
        [],
      ),
    );
    expect(api.createMultiRun).not.toHaveBeenCalled();
  });
  it.each([
    {
      label: "완료",
      status: "SUCCEEDED",
      providers: {
        cloudflare: "SUCCEEDED",
        google: "SUCCEEDED",
        openrouter: "SUCCEEDED",
      },
      editable: true,
    },
    {
      label: "실패",
      status: "FAILED",
      providers: {
        cloudflare: "FAILED",
        google: "FAILED",
        openrouter: "FAILED",
      },
      editable: false,
    },
    {
      label: "미확정",
      status: "PARTIAL",
      providers: {
        cloudflare: "UNKNOWN",
        google: "SUCCEEDED",
        openrouter: "FAILED",
      },
      editable: true,
    },
  ] as const)(
    "$status 상태에서 성공한 제공자 결과가 있을 때만 편집기에 진입한다",
    async ({ label, status, providers, editable }) => {
      vi.stubEnv("VITE_AUTH_MODE", "firebase");
      const stateFor = (providerStatus: RunProviderState["status"]) => ({
        ...state,
        status: providerStatus,
        result_run_id: providerStatus === "SUCCEEDED" ? "run1" : null,
        result_sha256: providerStatus === "SUCCEEDED" ? "hash" : null,
        error_code: providerStatus === "FAILED" ? "REQUEST_REJECTED" : null,
      });
      const statusRun: TranscriptionRun = {
        ...run,
        mode: "live",
        scenario: null,
        status,
        providers: {
          cloudflare: stateFor(providers.cloudflare),
          google: stateFor(providers.google),
          openrouter: stateFor(providers.openrouter),
        },
      };
      vi.mocked(api.runs).mockResolvedValue({ items: [statusRun] });
      render(
        <TranscriptionPanel
          job={job}
          writable
          cloudflareEnabled
          onOpenReview={vi.fn()}
        />,
      );

      expect(await screen.findByText(`Cloudflare Whisper · ${label}`)).toBeInTheDocument();
      if (editable) {
        expect(
          screen.getByRole("button", { name: "성공 결과 편집" }),
        ).toBeInTheDocument();
      } else {
        expect(
          screen.queryByRole("button", { name: "성공 결과 편집" }),
        ).not.toBeInTheDocument();
      }
    },
  );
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

const plan: ASRPlan = {
  version: 1,
  strategy: "webrtc_boundary",
  source_sha256: "audio-hash",
  sha256: "a".repeat(64),
  duration_ms: 61000,
  max_chunk_ms: 30000,
  overlap_ms: 200,
  vad_mode: 1,
  forced_boundary_count: 0,
  chunks: [
    { index: 0, start_ms: 0, end_ms: 27500 },
    { index: 1, start_ms: 27300, end_ms: 54800 },
    { index: 2, start_ms: 54600, end_ms: 61000 },
  ],
};
async function chooseVAD() {
  fireEvent.click(screen.getByRole("button", { name: "전사·결과" }));
  await waitFor(() => expect(api.runs).toHaveBeenCalled());
  fireEvent.change(screen.getByRole("combobox", { name: "전사 분할" }), {
    target: { value: "webrtc_boundary" },
  });
}
it("운영 3-ASR 화면에서 VAD 전처리 계획을 확인하고 실행에 사용한다", async () => {
  vi.stubEnv("VITE_AUTH_MODE", "firebase");
  vi.mocked(api.runs).mockResolvedValue({ items: [] });
  vi.mocked(api.cloudflareEstimate).mockResolvedValue({
    ...usageEstimate,
    segmentation_plan: plan,
  });
  vi.mocked(api.createMultiRun).mockResolvedValue({
    ...run,
    scenario: null,
    status: "QUEUED",
    mode: "live",
    segmentation_plan: plan,
  });
  render(
    <TranscriptionPanel
      job={{ ...job, sha256: "audio-hash" }}
      writable
      cloudflareEnabled
    />,
  );
  expect(screen.getByText("ASR 전처리·분할 계획")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("combobox", { name: "전사 분할" }), {
    target: { value: "webrtc_boundary" },
  });
  const start = screen.getByRole("button", { name: "3개 ASR 전사 시작" });
  expect(start).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  await screen.findByText(/강제 경계 0개/);
  expect(api.speechActivity).toHaveBeenCalledWith(
    { project_id: "p1", job_id: "j1" },
    1,
    expect.any(AbortSignal),
  );
  fireEvent.click(
    screen.getByRole("checkbox", { name: /전송할 권한과 동의를 확인/ }),
  );
  fireEvent.click(start);
  await waitFor(() =>
    expect(api.createMultiRun).toHaveBeenCalledWith(
      expect.objectContaining({ id: "j1" }),
      expect.any(String),
      {
        segmentation_strategy: "webrtc_boundary",
        vad_mode: 1,
        plan_sha256: plan.sha256,
      },
    ),
  );
});
it("VAD는 로컬 분석과 예상량 확인 뒤 고정한 계획을 전송한다", async () => {
  vi.mocked(api.runs).mockResolvedValue({ items: [] });
  vi.mocked(api.cloudflareEstimate).mockResolvedValue({
    ...usageEstimate,
    segmentation_plan: plan,
  });
  vi.mocked(api.createMultiRun).mockResolvedValue({
    ...run,
    status: "QUEUED",
    mode: "live",
    segmentation_plan: plan,
  });
  render(
    <TranscriptionPanel
      job={{ ...job, sha256: "audio-hash" }}
      writable
      cloudflareEnabled
    />,
  );
  await chooseVAD();
  const start = screen.getByRole("button", { name: "3개 ASR 실제 전사" });
  const consent = screen.getByRole("checkbox", { name: /학생 녹음이 아닌/ });
  fireEvent.click(consent);
  expect(start).toBeDisabled();
  expect(api.speechActivity).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  await screen.findByText(/강제 경계 0개/);
  expect(api.speechActivity).toHaveBeenCalledWith(
    { project_id: "p1", job_id: "j1" },
    1,
    expect.any(AbortSignal),
  );
  expect(consent).not.toBeChecked();
  fireEvent.click(consent);
  fireEvent.click(start);
  await waitFor(() =>
    expect(api.createMultiRun).toHaveBeenCalledWith(
      expect.objectContaining({ id: "j1" }),
      expect.any(String),
      {
        segmentation_strategy: "webrtc_boundary",
        vad_mode: 1,
        plan_sha256: plan.sha256,
      },
    ),
  );
});
it("모드를 바꾸면 이전 계획과 전송 확인을 비운다", async () => {
  vi.mocked(api.runs).mockResolvedValue({ items: [] });
  vi.mocked(api.cloudflareEstimate).mockResolvedValue({
    ...usageEstimate,
    segmentation_plan: plan,
  });
  render(
    <TranscriptionPanel
      job={{ ...job, sha256: "audio-hash" }}
      writable
      cloudflareEnabled
    />,
  );
  await chooseVAD();
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  await screen.findByText(/강제 경계 0개/);
  fireEvent.click(screen.getByRole("checkbox", { name: /학생 녹음이 아닌/ }));
  fireEvent.change(screen.getByRole("combobox", { name: "VAD 모드" }), {
    target: { value: "2" },
  });
  expect(
    screen.getByRole("button", { name: "3개 ASR 실제 전사" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("checkbox", { name: /학생 녹음이 아닌/ }),
  ).not.toBeChecked();
  expect(screen.queryByText(/강제 경계 0개/)).not.toBeInTheDocument();
});
it("다른 원본의 계획과 분석 실패는 실제 전사를 열지 않는다", async () => {
  vi.mocked(api.runs).mockResolvedValue({ items: [] });
  vi.mocked(api.cloudflareEstimate).mockResolvedValue({
    ...usageEstimate,
    segmentation_plan: { ...plan, source_sha256: "other" },
  });
  render(
    <TranscriptionPanel
      job={{ ...job, sha256: "audio-hash" }}
      writable
      cloudflareEnabled
    />,
  );
  await chooseVAD();
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  await screen.findByText("분할 계획의 출처가 다릅니다.");
  fireEvent.click(screen.getByRole("checkbox", { name: /학생 녹음이 아닌/ }));
  expect(
    screen.getByRole("button", { name: "3개 ASR 실제 전사" }),
  ).toBeDisabled();
  vi.mocked(api.speechActivity).mockRejectedValue(new Error("로컬 분석 실패"));
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  await screen.findByText("로컬 분석 실패");
  expect(api.createMultiRun).not.toHaveBeenCalled();
});
it("모드 변경 중 도착한 이전 분석은 계획으로 채택하지 않는다", async () => {
  vi.mocked(api.runs).mockResolvedValue({ items: [] });
  let finish!: () => void;
  vi.mocked(api.speechActivity).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve({} as never);
      }),
  );
  render(
    <TranscriptionPanel
      job={{ ...job, sha256: "audio-hash" }}
      writable
      cloudflareEnabled
    />,
  );
  await chooseVAD();
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  fireEvent.change(screen.getByRole("combobox", { name: "VAD 모드" }), {
    target: { value: "2" },
  });
  finish();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "분할안·예상량 확인" }),
    ).not.toBeDisabled(),
  );
  expect(api.cloudflareEstimate).not.toHaveBeenCalled();
  expect(api.createMultiRun).not.toHaveBeenCalled();
});

it("확인한 계획을 새로 계산하다 실패하면 이전 계획으로 접수하지 않는다", async () => {
  vi.mocked(api.runs).mockResolvedValue({ items: [] });
  vi.mocked(api.cloudflareEstimate).mockResolvedValue({
    ...usageEstimate,
    segmentation_plan: plan,
  });
  render(
    <TranscriptionPanel
      job={{ ...job, sha256: "audio-hash" }}
      writable
      cloudflareEnabled
    />,
  );
  await chooseVAD();
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  await screen.findByText(/강제 경계 0개/);
  fireEvent.click(screen.getByRole("checkbox", { name: /학생 녹음이 아닌/ }));
  vi.mocked(api.speechActivity).mockRejectedValueOnce(
    new Error("로컬 준비 실패"),
  );
  fireEvent.click(screen.getByRole("button", { name: "분할안·예상량 확인" }));
  await screen.findByText("로컬 준비 실패");
  expect(
    screen.getByRole("button", { name: "3개 ASR 실제 전사" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("checkbox", { name: /학생 녹음이 아닌/ }),
  ).not.toBeChecked();
});
