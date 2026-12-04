import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ResearchEvaluationPanel from "../components/ResearchEvaluationPanel";
import { api } from "../services/api";
import type {
  EvaluationSources,
  EvaluationResult,
  EvaluationReport,
  EvaluationInput,
} from "../types/research-evaluation";
import { evaluationConditions } from "../components/EvaluationResults";
vi.mock("../services/api", () => ({
  api: {
    pipelineReports: vi.fn(),
    evaluationSources: vi.fn(),
    previewEvaluation: vi.fn(),
    saveEvaluation: vi.fn(),
    evaluationReports: vi.fn(),
    evaluationReport: vi.fn(),
    exportEvaluation: vi.fn(),
  },
}));
const context = { project_id: "p1", job_id: "j1", run_id: "r1" };
function sources(): EvaluationSources {
  return {
    mode: "mock",
    source_sha256: "b".repeat(64),
    source_fingerprint: "a".repeat(64),
    run_revision: 2,
    writable: true,
    timing_list_complete: true,
    timing_sessions: [],
    conditions: Object.fromEntries(
      evaluationConditions.map((key) => [
        key,
        {
          available: key !== "assisted_review",
          reason: key === "assisted_review" ? "REVIEW_NOT_COMPLETED" : null,
          text: "현재 ASR 결과는 기준문이 아닙니다",
          models: ["fixture"],
        },
      ]),
    ) as EvaluationSources["conditions"],
  };
}
function result(): EvaluationResult {
  return {
    schema_version: 1,
    mode: "mock",
    reference_kind: "synthetic_example",
    source_fingerprint: "a".repeat(64),
    capture: sources(),
    engine: { name: "fixture", rapidfuzz: "3.14.7", normalization: "NFC" },
    five_condition_design_complete: false,
    improvement_claim_allowed: false,
    conditions: Object.fromEntries(
      evaluationConditions.map((key) => [
        key,
        {
          available: key !== "assisted_review",
          reason: key === "assisted_review" ? "REVIEW_NOT_COMPLETED" : null,
          metrics: {
            cer: { errors: 1, reference_units: 10, rate: 0.1 },
            wer: { errors: 1, reference_units: 5, rate: 0.2 },
          },
          human: Object.fromEntries(
            [
              "omission",
              "negation",
              "term",
              "speaker",
              "overlap",
              "human_reviewed",
            ].map((name) => [
              name,
              {
                numerator: 0,
                denominator: 0,
                unscored: 6,
                eligible: 6,
                rate: null,
                complete: false,
              },
            ]),
          ),
          timing: { review_active_ms: null, preprocessing_elapsed_ms: null },
        },
      ]),
    ) as EvaluationResult["conditions"],
  };
}
function report(input?: EvaluationInput): EvaluationReport {
  return {
    id: "report1",
    label: "저장 평가",
    created_at: "2026-12-04T00:00:00Z",
    report_sha256: "c".repeat(64),
    read_only: true,
    input:
      input ||
      ({
        reference_basis: "독립 합성 예시",
        units: [{ id: "u1", text: "보존한 기준문" }],
      } as EvaluationInput),
    result: result(),
  };
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.evaluationSources).mockResolvedValue(sources());
  vi.mocked(api.previewEvaluation).mockResolvedValue(result());
  vi.mocked(api.evaluationReports).mockResolvedValue({
    items: [],
    next_cursor: null,
  });
  vi.mocked(api.evaluationReport).mockResolvedValue(report());
  vi.mocked(api.saveEvaluation).mockImplementation(async (_, input) =>
    report(input),
  );
});

it("통합 근거 선택은 자료를 다시 요구하고 기준문은 유지하며 연결 ID·ZIP을 저장본에 연결한다", async () => {
  const reference = {
    id: "validation1",
    label: "연결 근거",
    created_at: "2026-12-04T00:00:00Z",
    report_sha256: "f".repeat(64),
    copy_sha256: "e".repeat(64),
    algorithm: "six-evidence-stages-v1",
    experimental_order_verified: false as const,
    summary: { total_units: 6, human_confirmed: 0, automatic_candidates: 0 },
  };
  vi.mocked(api.pipelineReports).mockResolvedValue({
    items: [
      {
        id: reference.id,
        label: reference.label,
        created_at: reference.created_at,
        report_sha256: reference.report_sha256,
      },
    ],
    next_cursor: null,
  });
  render(<ResearchEvaluationPanel context={context} />);
  await fill();
  fireEvent.click(screen.getByText("연결할 검증 보고서 불러오기"));
  await screen.findByLabelText("연결할 통합 검증");
  fireEvent.change(screen.getByLabelText("연결할 통합 검증"), {
    target: { value: "validation1" },
  });
  expect(screen.queryByLabelText("기준문 1")).not.toBeInTheDocument();
  vi.mocked(api.evaluationSources).mockResolvedValue({
    ...sources(),
    validation_report: reference,
  });
  const linkedResult = {
    ...result(),
    capture: { ...sources(), validation_report: reference },
  };
  vi.mocked(api.previewEvaluation).mockResolvedValue(linkedResult);
  vi.mocked(api.saveEvaluation).mockImplementation(async (_, input) => ({
    ...report(input),
    result: linkedResult,
  }));
  await load();
  expect(api.evaluationSources).toHaveBeenLastCalledWith(
    context,
    expect.any(AbortSignal),
    "validation1",
  );
  expect(screen.getByLabelText("기준문 1")).toHaveValue(
    "같은 높이에서 공을 떨어뜨리면 어떻게 될까?",
  );
  fireEvent.click(screen.getByLabelText("합성 예시 기준문임을 확인했습니다"));
  await preview();
  expect(
    vi.mocked(api.previewEvaluation).mock.calls[0][1].validation_report_id,
  ).toBe("validation1");
  fireEvent.click(screen.getByText("평가 보고서 저장"));
  await screen.findByRole("region", { name: "저장 보고서" });
  fireEvent.click(screen.getByText("평가 ZIP"));
  await waitFor(() =>
    expect(api.exportEvaluation).toHaveBeenCalledWith(
      context,
      "report1",
      "zip",
      expect.any(AbortSignal),
    ),
  );
  expect(screen.getByText("검증 근거 JSON")).toBeInTheDocument();
});
async function load() {
  fireEvent.click(screen.getByText("평가 자료 불러오기"));
  await screen.findByText(/보고서 저장 가능/);
}
async function fill() {
  await load();
  fireEvent.click(screen.getByText("합성 기준 예시 채우기"));
  fireEvent.click(screen.getByLabelText("합성 예시 기준문임을 확인했습니다"));
}
async function preview() {
  fireEvent.click(screen.getByText("평가 미리보기"));
  await screen.findByRole("region", { name: "평가 결과" });
}
it("열기만으로 요청하거나 전사·저장하지 않으며 합성 기준은 ASR을 복사하지 않는다", async () => {
  render(<ResearchEvaluationPanel context={context} />);
  fireEvent.click(screen.getByText("연구 평가 보고서"));
  expect(api.evaluationSources).not.toHaveBeenCalled();
  await fill();
  expect(screen.getByLabelText("기준문 1")).toHaveValue(
    "같은 높이에서 공을 떨어뜨리면 어떻게 될까?",
  );
  expect(screen.getByText("평가 보고서 저장")).toBeDisabled();
  await preview();
  const input = vi.mocked(api.previewEvaluation).mock.calls[0][1];
  expect(input.units).toHaveLength(6);
  expect(input.source_fingerprint).toBe("a".repeat(64));
  expect(input.reference_independent).toBe(false);
  expect(input.assessments).toEqual({});
  expect(api.saveEvaluation).not.toHaveBeenCalled();
  expect(screen.getByText(/5조건 실험 완료나 성능 개선/)).toBeInTheDocument();
  expect(screen.getAllByText("미판정 (0/0; 미판정 6/6)")).toHaveLength(24);
});
it("발화 존재·부정·용어·화자·겹침 판정과 직접 측정 시간을 선택 조건에만 보낸다", async () => {
  render(<ResearchEvaluationPanel context={context} />);
  await load();
  fireEvent.change(screen.getByLabelText("기준문 1"), {
    target: { value: "부정하지 않는다." },
  });
  fireEvent.change(screen.getByLabelText("기준문 근거"), {
    target: { value: "독립 수동 기준" },
  });
  fireEvent.change(screen.getByLabelText("기준 화자 1"), {
    target: { value: "화자 A" },
  });
  fireEvent.change(screen.getByLabelText("검사 용어 1 (쉼표 구분)"), {
    target: { value: "질량,높이" },
  });
  fireEvent.click(screen.getByLabelText("부정 검사 1"));
  fireEvent.click(screen.getByLabelText("겹침 검사 1"));
  fireEvent.change(screen.getByLabelText("발화 1 존재"), {
    target: { value: "missing" },
  });
  fireEvent.change(screen.getByLabelText("발화 1 부정"), {
    target: { value: "error" },
  });
  fireEvent.change(screen.getByLabelText("발화 1 용어 2"), {
    target: { value: "correct" },
  });
  fireEvent.change(screen.getByLabelText("발화 1 화자"), {
    target: { value: "correct" },
  });
  fireEvent.change(screen.getByLabelText("발화 1 겹침"), {
    target: { value: "error" },
  });
  fireEvent.change(screen.getByLabelText("발화 1 사람 검토"), {
    target: { value: "yes" },
  });
  fireEvent.change(screen.getByLabelText("전처리 시작"), {
    target: { value: "2026-12-04T10:00" },
  });
  fireEvent.change(screen.getByLabelText("전처리 종료"), {
    target: { value: "2026-12-04T10:05" },
  });
  fireEvent.change(screen.getByLabelText("전처리 측정 근거"), {
    target: { value: "별도 시계" },
  });
  fireEvent.click(
    screen.getByLabelText(
      "독립적으로 확인한 비민감 기준문이며 사용 권한이 있습니다",
    ),
  );
  await preview();
  const input = vi.mocked(api.previewEvaluation).mock.calls[0][1];
  expect(input.reference_independent).toBe(true);
  expect(input.assessments.cloudflare?.scores[input.units[0].id]).toEqual({
    presence: "missing",
    reviewed: "yes",
    negation: "error",
    terms: ["unscored", "correct"],
    speaker: "correct",
    overlap: "error",
  });
  expect(input.assessments.cloudflare?.preprocessing_start).toMatch(/Z$/);
  expect(input.assessments.google).toBeUndefined();
});
it("저장 응답이 유실되면 같은 ID로 수동 재시도하고 저장본만 내보낸다", async () => {
  vi.mocked(api.saveEvaluation)
    .mockRejectedValueOnce(new Error("응답 미확인"))
    .mockImplementationOnce(async (_, input) => report(input));
  render(<ResearchEvaluationPanel context={context} />);
  await fill();
  await preview();
  fireEvent.click(screen.getByText("평가 보고서 저장"));
  await screen.findByRole("alert");
  expect(api.saveEvaluation).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByText("평가 보고서 저장"));
  await screen.findByRole("region", { name: "저장 보고서" });
  expect(vi.mocked(api.saveEvaluation).mock.calls[0][1].request_id).toBe(
    vi.mocked(api.saveEvaluation).mock.calls[1][1].request_id,
  );
  fireEvent.click(screen.getByText("평가 JSON"));
  await waitFor(() =>
    expect(api.exportEvaluation).toHaveBeenCalledWith(
      context,
      "report1",
      "json",
      expect.any(AbortSignal),
    ),
  );
});
it("기준문을 바꾸면 이전 판정·확인·미리보기를 지우고 새 저장을 막는다", async () => {
  render(<ResearchEvaluationPanel context={context} />);
  await fill();
  fireEvent.change(screen.getByLabelText("발화 1 존재"), {
    target: { value: "present" },
  });
  await preview();
  fireEvent.change(screen.getByLabelText("기준문 1"), {
    target: { value: "새 독립 기준" },
  });
  expect(
    screen.queryByRole("region", { name: "평가 결과" }),
  ).not.toBeInTheDocument();
  expect(screen.getByLabelText("발화 1 존재")).toHaveValue("unscored");
  expect(
    screen.getByLabelText("합성 예시 기준문임을 확인했습니다"),
  ).not.toBeChecked();
  expect(screen.getByText("평가 보고서 저장")).toBeDisabled();
});
it("409에서는 입력을 보존하고 자동 재시도하지 않으며 자료 재조회는 판정을 초기화한다", async () => {
  vi.mocked(api.previewEvaluation).mockRejectedValueOnce(
    new Error("버전이 바뀌었습니다"),
  );
  render(<ResearchEvaluationPanel context={context} />);
  await fill();
  fireEvent.click(screen.getByText("평가 미리보기"));
  await screen.findByRole("alert");
  expect(api.previewEvaluation).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("기준문 1")).toHaveValue(
    "같은 높이에서 공을 떨어뜨리면 어떻게 될까?",
  );
  await load();
  expect(
    screen.getByLabelText("합성 예시 기준문임을 확인했습니다"),
  ).not.toBeChecked();
});
it("공유 읽기 사용자는 새 보고서를 저장하지 못하고 기존 보고서를 독립 조회한다", async () => {
  vi.mocked(api.evaluationSources).mockResolvedValue({
    ...sources(),
    writable: false,
  });
  vi.mocked(api.evaluationReports).mockResolvedValue({
    items: [report()],
    next_cursor: null,
  });
  render(<ResearchEvaluationPanel context={context} />);
  fireEvent.click(screen.getByText("평가 자료 불러오기"));
  await screen.findByText(/읽기 전용/);
  expect(screen.queryByText("평가 보고서 저장")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("저장 보고서 불러오기"));
  await screen.findByText(/저장 평가 · 2026/);
  fireEvent.click(screen.getByText(/저장 평가 · 2026/));
  await screen.findByRole("region", { name: "저장 보고서" });
  expect(api.saveEvaluation).not.toHaveBeenCalled();
});
it("원본 조회가 실패해도 저장 보고서와 페이지·내보내기는 별도로 열 수 있다", async () => {
  vi.mocked(api.evaluationSources).mockRejectedValue(new Error("원본 없음"));
  vi.mocked(api.evaluationReports)
    .mockResolvedValueOnce({ items: [report()], next_cursor: "next" })
    .mockResolvedValueOnce({
      items: [{ ...report(), id: "report2", label: "둘째 보고서" }],
      next_cursor: null,
    });
  render(<ResearchEvaluationPanel context={context} />);
  fireEvent.click(screen.getByText("평가 자료 불러오기"));
  await screen.findByRole("alert");
  fireEvent.click(screen.getByText("저장 보고서 불러오기"));
  await screen.findByText(/저장 평가 · 2026/);
  fireEvent.click(screen.getByText("보고서 더 보기"));
  await screen.findByText(/둘째 보고서/);
  fireEvent.click(screen.getByText(/저장 평가 · 2026/));
  const saved = await screen.findByRole("region", { name: "저장 보고서" });
  expect(within(saved).getByText("보존한 기준문")).toBeInTheDocument();
  expect(api.evaluationReports).toHaveBeenLastCalledWith(
    context,
    "next",
    expect.any(AbortSignal),
  );
});
it("작업 전환 시 이전 요청을 취소하고 늦은 결과를 새 작업에 표시하지 않는다", async () => {
  let resolve!: (value: EvaluationSources) => void;
  vi.mocked(api.evaluationSources).mockReturnValueOnce(
    new Promise((done) => {
      resolve = done;
    }),
  );
  const view = render(<ResearchEvaluationPanel context={context} />);
  fireEvent.click(screen.getByText("평가 자료 불러오기"));
  const signal = vi.mocked(api.evaluationSources).mock.calls[0][1]!;
  view.rerender(
    <ResearchEvaluationPanel context={{ ...context, run_id: "r2" }} />,
  );
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(sources()));
  expect(screen.queryByText(/보고서 저장 가능/)).not.toBeInTheDocument();
});
