import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ValidationPipelinePanel from "../components/ValidationPipelinePanel";
import { api } from "../services/api";
import type { Transcript } from "../types";
import type {
  PipelineOptions,
  PipelinePreview,
  PipelineReport,
  PipelineResult,
  ValidationStage,
} from "../types/validation-pipeline";
vi.mock("../services/api", () => ({
  api: {
    previewPipeline: vi.fn(),
    savePipeline: vi.fn(),
    pipelineReports: vi.fn(),
    pipelineReport: vi.fn(),
    exportPipeline: vi.fn(),
  },
}));
const context = { project_id: "p1", job_id: "j1", run_id: "r1" };
const keys: ValidationStage[] = [
  "agreement",
  "speech",
  "terms",
  "speaker",
  "additional",
  "human",
];
const options: PipelineOptions = {
  glossary: [],
  perform_vad: true,
  vad_mode: 1,
};
function result(count = 2): PipelineResult {
  const units = Array.from({ length: count }, (_, i) => ({
    id: `v${i + 1}`,
    kind: "asr" as const,
    start_ms: i * 1000,
    end_ms: (i + 1) * 1000,
    candidates: [
      {
        provider: "cloudflare",
        text: `합성 발화 ${i + 1}`,
        segment_ids: [`s${i + 1}`],
      },
    ],
    review_ids: [`s${i + 1}`],
    terms: [],
    flags: [],
    automatic_candidate: false,
    human_confirmed: false,
    needs_review: true,
    priority: "normal" as const,
    priority_score: 30,
    stages: Object.fromEntries(
      keys.map((key) => [
        key,
        {
          status:
            key === "speech" || key === "terms"
              ? "NOT_ANALYZED"
              : key === "additional"
                ? "NOT_REQUESTED"
                : "HOLD",
          reasons: [
            key === "speech"
              ? "MOCK_TEXT_NOT_FROM_AUDIO"
              : "HUMAN_REVIEW_PENDING",
          ],
        },
      ]),
    ) as PipelineResult["units"][0]["stages"],
  }));
  return {
    schema_version: 1,
    algorithm: "six-evidence-stages-v1",
    source_fingerprint: "a".repeat(64),
    mode: "mock",
    capture: {
      source_sha256: "b".repeat(64),
      result_hashes: { cloudflare: "c".repeat(64) },
      run_revision: 9,
      options,
      catalog: { revision: 0, version_id: null, source: null, term_count: 0 },
      review: {
        structure_revision: 0,
        segment_revisions: Object.fromEntries(
          units.map((row, i) => [`s${i + 1}`, 1]),
        ),
        content_sha256: "d".repeat(64),
      },
    },
    vad: null,
    vad_reason: "MOCK_TEXT_NOT_FROM_AUDIO",
    units,
    parent_report_id: null,
    selected_units: [],
    external_asr_calls: 0,
    official_curriculum_verified: false,
    automatic_is_human_confirmation: false,
    summary: {
      total_units: count,
      automatic_candidates: 0,
      human_confirmed: 0,
      needs_review: count,
      high_priority: 0,
      human_confirmation_rate: 0,
      stages: Object.fromEntries(
        keys.map((key) => [
          key,
          {
            PASS: 0,
            HOLD:
              key === "speech" || key === "terms" || key === "additional"
                ? 0
                : count,
            NOT_ANALYZED: key === "speech" || key === "terms" ? count : 0,
            NOT_REQUESTED: key === "additional" ? count : 0,
            denominator:
              key === "speech" || key === "terms" || key === "additional"
                ? 0
                : count,
            pass_rate:
              key === "speech" || key === "terms" || key === "additional"
                ? null
                : 0,
          },
        ]),
      ) as PipelineResult["summary"]["stages"],
      cumulative: [
        {
          through: "agreement",
          passed: 0,
          eligible: count,
          total: count,
          rate: 0,
          eligible_rate: 0,
        },
      ],
    },
  };
}
function preview(data = result()): PipelinePreview {
  return { result: data, result_sha256: "e".repeat(64), writable: true };
}
function report(data = result()): PipelineReport {
  return {
    ...context,
    id: "report1",
    label: "저장 검증",
    created_at: "2026-12-04T00:00:00Z",
    read_only: true,
    report_sha256: "f".repeat(64),
    result_sha256: "e".repeat(64),
    result: data,
    input: {
      ...options,
      label: "저장 검증",
      source_fingerprint: data.source_fingerprint,
      expected_result_sha256: "e".repeat(64),
    },
  };
}
const transcript: Transcript = {
  id: "r1",
  title: "합성 전사",
  mode: "mock",
  edits: [],
  structure_revision: 0,
  all_segment_revisions: { s1: 1, s2: 1 },
  segments: ["s1", "s2"].map((id, index) => ({
    id,
    revision: 1,
    start_ms: index * 1000,
    end_ms: (index + 1) * 1000,
    speaker: "화자 미지정",
    text: "합성 발화",
    original_text: "합성 발화",
    candidates: [],
    agreement: "SINGLE_PROVIDER" as const,
    status: "NEEDS_REVIEW" as const,
    reviewed_by: null,
    reasons: [],
  })),
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.previewPipeline).mockResolvedValue(preview());
  vi.mocked(api.savePipeline).mockResolvedValue(report());
  vi.mocked(api.pipelineReports).mockResolvedValue({
    items: [report()],
    next_cursor: null,
  });
  vi.mocked(api.pipelineReport).mockResolvedValue(report());
});
async function openSaved() {
  fireEvent.click(screen.getByText("저장 검증 불러오기"));
  const row = await screen.findByText(/저장 검증 · 2026/);
  fireEvent.click(row);
  await screen.findByText("저장 검증 · 저장 당시 읽기 전용");
}
async function runPreview() {
  fireEvent.click(screen.getByText("통합 검증 미리보기"));
  await screen.findByText("검증 미리보기 · 미저장");
}
it("패널을 열기만 하면 무요청이며 명시적 미리보기에서 단계/미분석 분모를 표시한다", async () => {
  render(<ValidationPipelinePanel context={context} />);
  fireEvent.click(screen.getByText("통합 검증·검토 우선순위"));
  expect(api.previewPipeline).not.toHaveBeenCalled();
  await runPreview();
  expect(api.previewPipeline).toHaveBeenCalledWith(
    context,
    options,
    expect.any(AbortSignal),
  );
  expect(api.savePipeline).not.toHaveBeenCalled();
  expect(
    screen.getByText(/자동 문제 미발견은 연구자 확인과 별개/),
  ).toBeInTheDocument();
  expect(screen.getAllByText("0/0 · —")).toHaveLength(3);
  expect(screen.getByText("선택 구간 문맥 재분석")).toBeDisabled();
});
it("선택은 저장 보고서에서만 가능하며 저장 당시 설정·부모 ID·선택 구간만 재분석한다", async () => {
  render(<ValidationPipelinePanel context={context} />);
  await openSaved();
  fireEvent.change(screen.getByLabelText("중요 표현 (쉼표·줄바꿈)"), {
    target: { value: "새 설정" },
  });
  fireEvent.click(screen.getByLabelText("검증 구간 v2 선택"));
  fireEvent.click(screen.getByText("선택 구간 문맥 재분석"));
  await screen.findByText("검증 미리보기 · 미저장");
  expect(api.previewPipeline).toHaveBeenCalledWith(
    context,
    { ...options, parent_report_id: "report1", selected_units: ["v2"] },
    expect.any(AbortSignal),
  );
  expect(api.savePipeline).not.toHaveBeenCalled();
});
it("저장 응답 유실 후 자동 재시도 없이 같은 ID/버전/결과 해시로 수동 재시도한다", async () => {
  vi.mocked(api.savePipeline)
    .mockRejectedValueOnce(new Error("응답 미확인"))
    .mockResolvedValueOnce(report());
  render(<ValidationPipelinePanel context={context} />);
  await runPreview();
  fireEvent.click(screen.getByText("검증 보고서 저장"));
  await screen.findByRole("alert");
  expect(api.savePipeline).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByText("검증 보고서 저장"));
  await screen.findByText("저장 검증 · 저장 당시 읽기 전용");
  const calls = vi.mocked(api.savePipeline).mock.calls;
  expect(calls[0][1].request_id).toBe(calls[1][1].request_id);
  expect(calls[0][1].expected_result_sha256).toBe("e".repeat(64));
  expect(calls[0][1].source_fingerprint).toBe("a".repeat(64));
  fireEvent.click(screen.getByText("검증 CSV"));
  await waitFor(() =>
    expect(api.exportPipeline).toHaveBeenCalledWith(
      context,
      "report1",
      "csv",
      expect.any(AbortSignal),
    ),
  );
});
it("편집 초안이나 저장 버전 변경 시 분석·선택·구간 이동/저장을 막고 기존 보고서를 보존한다", async () => {
  const onPlay = vi.fn(),
    onNavigate = vi.fn();
  const view = render(
    <ValidationPipelinePanel
      context={context}
      transcript={transcript}
      onPlay={onPlay}
      onNavigate={onNavigate}
    />,
  );
  await openSaved();
  fireEvent.click(screen.getByText("v1 구간 듣기"));
  expect(onPlay).toHaveBeenCalledWith({ start_ms: 0, end_ms: 1000 });
  fireEvent.click(screen.getByText("v1 발화 보기 · s1"));
  expect(onNavigate).toHaveBeenCalledWith("s1");
  view.rerender(
    <ValidationPipelinePanel
      context={context}
      transcript={{ ...transcript, all_segment_revisions: { s1: 2, s2: 1 } }}
      onPlay={onPlay}
      onNavigate={onNavigate}
    />,
  );
  expect(
    screen.getByText(/현재 저장 검토본과 버전이 다릅니다/),
  ).toBeInTheDocument();
  expect(screen.getByText("v1 구간 듣기")).toBeDisabled();
  expect(screen.getByLabelText("검증 구간 v1 선택")).toBeDisabled();
  expect(
    screen.getByText("저장 검증 · 저장 당시 읽기 전용"),
  ).toBeInTheDocument();
  view.rerender(
    <ValidationPipelinePanel
      context={context}
      transcript={transcript}
      disabled
    />,
  );
  expect(screen.getByText("통합 검증 미리보기")).toBeDisabled();
});
it("읽기 권한 결과는 저장을 막고 설정 변경은 미리보기를 무효화한다", async () => {
  vi.mocked(api.previewPipeline).mockResolvedValue({
    ...preview(),
    writable: false,
  });
  render(<ValidationPipelinePanel context={context} />);
  await runPreview();
  expect(screen.getByText("검증 보고서 저장")).toBeDisabled();
  fireEvent.click(screen.getByLabelText("로컬 VAD 음성 검사"));
  expect(screen.queryByText("검증 미리보기 · 미저장")).not.toBeInTheDocument();
});
it("저장 보고서와 구간은 페이지로 표시하며 25개 선택 상한을 지킨다", async () => {
  const large = report(result(28));
  vi.mocked(api.pipelineReport).mockResolvedValue(large);
  vi.mocked(api.pipelineReports)
    .mockResolvedValueOnce({ items: [large], next_cursor: "next" })
    .mockResolvedValueOnce({ items: [], next_cursor: null });
  render(<ValidationPipelinePanel context={context} />);
  await openSaved();
  expect(screen.getAllByRole("checkbox", { name: /검증 구간/ })).toHaveLength(
    20,
  );
  fireEvent.click(screen.getByText("검증 구간 더 보기"));
  for (let i = 1; i <= 25; i++)
    fireEvent.click(screen.getByLabelText(`검증 구간 v${i} 선택`));
  expect(screen.getByLabelText("검증 구간 v26 선택")).toBeDisabled();
  expect(screen.getByLabelText("검증 구간 v1 선택")).not.toBeDisabled();
  fireEvent.click(screen.getByText("검증 보고서 더 보기"));
  await waitFor(() =>
    expect(api.pipelineReports).toHaveBeenLastCalledWith(
      context,
      "next",
      expect.any(AbortSignal),
    ),
  );
}, 10_000);
it("자료 없음·409에서도 자동 재시도하지 않고 저장 보고서는 따로 조회한다", async () => {
  vi.mocked(api.previewPipeline).mockRejectedValue(new Error("자료 버전 변경"));
  render(<ValidationPipelinePanel context={context} />);
  fireEvent.click(screen.getByText("통합 검증 미리보기"));
  await screen.findByRole("alert");
  expect(api.previewPipeline).toHaveBeenCalledTimes(1);
  await openSaved();
  expect(
    screen.getByText("저장 검증 · 저장 당시 읽기 전용"),
  ).toBeInTheDocument();
});
it("작업 전환 시 요청 취소와 늦은 결과 폐기로 다른 실행의 결과를 섞지 않는다", async () => {
  let resolve!: (value: PipelinePreview) => void;
  vi.mocked(api.previewPipeline).mockReturnValueOnce(
    new Promise((done) => {
      resolve = done;
    }),
  );
  const view = render(<ValidationPipelinePanel context={context} />);
  fireEvent.click(screen.getByText("통합 검증 미리보기"));
  const signal = vi.mocked(api.previewPipeline).mock.calls[0][2]!;
  view.rerender(
    <ValidationPipelinePanel context={{ ...context, run_id: "r2" }} />,
  );
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(preview()));
  expect(screen.queryByText("검증 미리보기 · 미저장")).not.toBeInTheDocument();
});
