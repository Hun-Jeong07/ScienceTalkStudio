import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ComparisonPanel from "../components/ComparisonPanel";
import { api } from "../services/api";
import type { ComparisonReport } from "../types/validation";

vi.mock("../services/api", () => ({
  api: { compareRun: vi.fn(), evaluate: vi.fn() },
}));
const context = { project_id: "p", job_id: "j", run_id: "r" };
const report: ComparisonReport = {
  mode: "mock",
  run_id: "r",
  source_sha256: "hash",
  result_hashes: {},
  successful_providers: ["cloudflare", "google", "openrouter"],
  provider_states: {},
  glossary: [],
  not_run: [],
  summary: {
    total_units: 2,
    comparable_units: 2,
    auto_pass_units: 1,
    review_units: 1,
    auto_pass_rate: 0.5,
    comparable_pass_rate: 0.5,
    duration_pass_rate: 0.5,
    timed_duration_ms: 2000,
    auto_pass_duration_ms: 1000,
    status_counts: { AGREED: 1, PARTIAL_AGREEMENT: 1 },
  },
  segments: [
    {
      id: "v1",
      start_ms: 0,
      end_ms: 1000,
      status: "AGREED",
      flags: [],
      missing_providers: [],
      candidates: [{ provider: "cloudflare", text: "같은 발화", segments: [] }],
      character_vote: null,
      word_vote: null,
      comparable: true,
      auto_pass: true,
    },
    {
      id: "v2",
      start_ms: 1000,
      end_ms: 2000,
      status: "PARTIAL_AGREEMENT",
      flags: ["NUMBER_DIFFERENCE"],
      missing_providers: [],
      candidates: [
        { provider: "cloudflare", text: "3kg", segments: [] },
        { provider: "google", text: "4kg", segments: [] },
      ],
      character_vote: { text: "3kg", unresolved_count: 1, disputed: [] },
      word_vote: { text: "3kg", unresolved_count: 1, disputed: [] },
      comparable: true,
      auto_pass: false,
    },
  ],
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.compareRun).mockResolvedValue(report);
});
afterEach(() => vi.unstubAllGlobals());
async function open() {
  render(<ComparisonPanel context={context} />);
  fireEvent.click(screen.getByRole("button", { name: "결과 비교" }));
  await screen.findByText(/연구자 확인 필요/);
}

it("명시적으로 열 때만 비교하고 모의 상태·분모·원문과 위험 필터를 제공한다", async () => {
  render(<ComparisonPanel context={context} />);
  expect(api.compareRun).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "결과 비교" }));
  await screen.findByText(/합성 결과/);
  expect(screen.getByText("1 / 2")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("비교 필터"), {
    target: { value: "risk" },
  });
  expect(screen.queryByText("같은 발화")).not.toBeInTheDocument();
  expect(screen.getByText("수치 차이")).toBeInTheDocument();
  expect(
    screen.getByText("3kg", { selector: ".comparison-candidate p" }),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("전사 검색"), {
    target: { value: "없음" },
  });
  expect(screen.getByText("해당 구간이 없습니다.")).toBeInTheDocument();
});
it("한 제공자는 합의로 표시하지 않으며 사용자 용어와 실패를 처리한다", async () => {
  vi.mocked(api.compareRun).mockResolvedValue({
    ...report,
    mode: "live",
    successful_providers: ["cloudflare"],
    segments: [],
    summary: {
      ...report.summary,
      total_units: 0,
      auto_pass_units: 0,
      auto_pass_rate: null,
    },
  });
  await open();
  expect(screen.getByRole("status")).toHaveTextContent(
    "완료된 제공자가 2개 미만입니다.",
  );
});
it("용어를 다시 비교할 때 전송하고 오류를 표시한다", async () => {
  await open();
  fireEvent.change(screen.getByLabelText("검토 용어 (쉼표로 구분)"), {
    target: { value: "질량, 가속도" },
  });
  vi.mocked(api.compareRun).mockRejectedValueOnce(
    new Error("권한이 변경됐습니다."),
  );
  fireEvent.click(screen.getByRole("button", { name: "다시 비교" }));
  await screen.findByRole("alert");
  expect(api.compareRun).toHaveBeenLastCalledWith(context, ["질량", "가속도"]);
  expect(screen.getByRole("alert")).toHaveTextContent("권한이 변경됐습니다.");
});
it("평가 입력 변경 시 이전 수치를 지우고 정답 0 분모를 표시한다", async () => {
  await open();
  vi.mocked(api.evaluate).mockResolvedValue({
    normalization: "NFC",
    cer: {
      errors: 1,
      reference_units: 0,
      hypothesis_units: 1,
      substitutions: 0,
      deletions: 0,
      insertions: 1,
      rate: null,
    },
    wer: {
      errors: 1,
      reference_units: 0,
      hypothesis_units: 1,
      substitutions: 0,
      deletions: 0,
      insertions: 1,
      rate: null,
    },
  });
  fireEvent.click(screen.getByText("정답 전사와 비교"));
  fireEvent.change(screen.getByLabelText("평가할 전사"), {
    target: { value: "가" },
  });
  fireEvent.click(screen.getByRole("button", { name: "오류율 계산" }));
  await screen.findByText("CER —");
  expect(api.evaluate).toHaveBeenCalledWith("", "가");
  fireEvent.change(screen.getByLabelText("정답 전사"), {
    target: { value: "나" },
  });
  expect(screen.queryByText("CER —")).not.toBeInTheDocument();
});
it("보고서 링크를 새로 만들거나 닫을 때 메모리 URL을 해제한다", async () => {
  const revoke = vi.fn();
  const create = vi.fn(() => "blob:comparison");
  const NativeURL = URL;
  vi.stubGlobal(
    "URL",
    class extends NativeURL {
      static createObjectURL = create;
      static revokeObjectURL = revoke;
    },
  );
  const view = render(<ComparisonPanel context={context} />);
  fireEvent.click(screen.getByRole("button", { name: "결과 비교" }));
  await screen.findByText(/합성 결과/);
  fireEvent.click(screen.getByRole("button", { name: "비교 JSON 준비" }));
  expect(screen.getByRole("link", { name: "비교 JSON 받기" })).toHaveAttribute(
    "download",
    "sciencetalk-comparison-r.json",
  );
  view.unmount();
  expect(revoke).toHaveBeenCalledWith("blob:comparison");
});
it("실행을 바꾸거나 닫은 뒤 도착한 응답을 표시하지 않는다", async () => {
  let resolve!: (v: ComparisonReport) => void;
  vi.mocked(api.compareRun).mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const view = render(<ComparisonPanel context={context} />);
  fireEvent.click(screen.getByRole("button", { name: "결과 비교" }));
  view.unmount();
  await act(async () => resolve(report));
  await waitFor(() =>
    expect(screen.queryByText(/합성 결과/)).not.toBeInTheDocument(),
  );
});
