import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import TermStatisticsPanel from "../components/TermStatisticsPanel";
import { emptyResearch } from "./research-fixture";
import { api } from "../services/api";
import { termCSV, tfidfCSV } from "../services/term-export";
import type { Transcript } from "../types";
import type { TermStatistics } from "../types/term-statistics";

vi.mock("../services/api", () => ({ api: { termStatistics: vi.fn() } }));
const context = { project_id: "p", job_id: "j", run_id: "r" };
const transcript: Transcript = {
  id: "r",
  title: "합성 검증",
  mode: "live",
  edits: [],
  structure_revision: 4,
  source: {
    provider: "cloudflare",
    model: "test",
    source_sha256: "audio",
    result_sha256: "result",
  },
  segments: [
    {
      id: "s1",
      revision: 2,
      text: " 질량 질량 ",
      original_text: "질량",
      speaker: "화자 A",
      status: "REVIEWED",
      agreement: "SINGLE_PROVIDER",
      start_ms: 0,
      end_ms: 1000,
      candidates: [],
      reasons: [],
      reviewed_by: "u",
    },
  ],
};
const mass = {
  term: "질량",
  pos: "NNG",
  count: 3,
  segment_count: 2,
  per_1000: 600,
};
const report: TermStatistics = {
  ...structuredClone(emptyResearch),
  ...context,
  source_sha256: "audio",
  result_sha256: "result",
  structure_revision: 4,
  segment_revisions: { s1: 2 },
  reviewed_segment_ids: ["s1"],
  scope: "server_saved_reviewed_active",
  complete: true,
  engine: {
    name: "Kiwi",
    version: "0.25.1",
    model_version: "0.25.0",
    model_type: "cong",
    used: true,
    typos: null,
    normalize_coda: false,
    integrate_allomorph: false,
    lowercase: false,
    unit: "form_and_pos",
    rate_denominator: "included_tokens",
  },
  options: {
    profile: "nouns",
    tfidf_unit: "utterance",
    topic_count: 0,
    include_numbers: false,
    stopwords: [],
  },
  tfidf: {
    document_unit: "utterance",
    document_count: 2,
    nonempty_document_count: 2,
    vocabulary_size: 2,
    terms: [
      {
        term: "질량",
        pos: "NNG",
        count: 3,
        document_frequency: 2,
        idf: 1,
        score: 0.65,
      },
    ],
    documents: [
      {
        id: "s1",
        label: "검토 발화 1 · 화자 A",
        segment_ids: ["s1"],
        included_tokens: 3,
        terms: [
          {
            term: "질량",
            pos: "NNG",
            count: 2,
            document_frequency: 2,
            idf: 1,
            score: 0.8,
          },
        ],
      },
      {
        id: "s2",
        label: "검토 발화 2 · 화자 B",
        segment_ids: ["s2"],
        included_tokens: 2,
        terms: [
          {
            term: "질량",
            pos: "NNG",
            count: 1,
            document_frequency: 2,
            idf: 1,
            score: 0.5,
          },
        ],
      },
    ],
    method: {
      implementation: "sciencetalk_sparse_tfidf_v1",
      tf: "raw_count",
      idf: "ln((1+N)/(1+df))+1",
      norm: "l2",
      global_score: "mean_over_all_documents",
      zero_term_documents: "included_in_N",
      round_decimals: 8,
    },
  },
  included_pos: ["NNG", "NNP", "SL", "SH"],
  counts: {
    active: 4,
    analyzed: 2,
    needs_review: 1,
    unresolved: 1,
    empty_reviewed: 0,
  },
  included_tokens: 5,
  emitted_tokens: 12,
  unique_terms: 2,
  terms: [
    mass,
    { term: "속도", pos: "NNG", count: 2, segment_count: 1, per_1000: 400 },
  ],
  speakers: [
    {
      speaker: "화자 A",
      segment_count: 1,
      included_tokens: 3,
      terms: [{ ...mass, count: 2, segment_count: 1, per_1000: 666.667 }],
    },
    {
      speaker: "화자 B",
      segment_count: 1,
      included_tokens: 2,
      terms: [{ ...mass, count: 1, segment_count: 1, per_1000: 500 }],
    },
  ],
};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.termStatistics).mockResolvedValue(structuredClone(report));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = (disabled = false) =>
  render(
    <TermStatisticsPanel
      context={context}
      transcript={transcript}
      disabled={disabled}
    />,
  );
const analyze = async () => {
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  await screen.findByText(/분석 2발화/);
};

it("명시 실행으로만 분석하고 저장된 원문과 전사문은 변경하지 않는다", async () => {
  const before = structuredClone(transcript);
  show();
  expect(api.termStatistics).not.toHaveBeenCalled();
  await analyze();
  expect(api.termStatistics).toHaveBeenCalledWith(
    context,
    report.options,
    expect.any(AbortSignal),
  );
  expect(screen.getByText(/제외: 검토 전 1 · 미해결 1/)).toBeInTheDocument();
  expect(screen.getByText(/Kiwi 0.25.1/)).toBeInTheDocument();
  expect(transcript).toEqual(before);
});

it("전체·화자별 빈도와 서로 다른 분모를 표시하고 용어를 검색한다", async () => {
  show();
  await analyze();
  expect(screen.getByText(/포함 형태소 5개 × 1,000/)).toBeInTheDocument();
  expect(
    within(screen.getByRole("table", { name: /전체 용어 빈도/ })).getByText(
      "600.000",
    ),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("빈도 범위"), {
    target: { value: "0" },
  });
  expect(screen.getByText(/포함 형태소 3개 × 1,000/)).toBeInTheDocument();
  expect(
    within(screen.getByRole("table", { name: /화자 A 용어 빈도/ })).getByText(
      "666.667",
    ),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("용어 검색"), {
    target: { value: "없는용어" },
  });
  expect(screen.getByText("조건에 맞는 용어가 없습니다.")).toBeInTheDocument();
});

it("품사·숫자·제외어 설정을 보내고 설정이 바뀌면 이전 결과를 숨긴다", async () => {
  show();
  await analyze();
  fireEvent.change(screen.getByLabelText("품사 범위"), {
    target: { value: "content" },
  });
  expect(screen.queryByText(/분석 2발화/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("숫자·수사 포함"));
  fireEvent.change(screen.getByLabelText("제외어 (한 줄에 하나)"), {
    target: { value: " 질량 \n질량\nkg" },
  });
  await analyze();
  expect(api.termStatistics).toHaveBeenLastCalledWith(
    context,
    {
      profile: "content",
      tfidf_unit: "utterance",
      topic_count: 0,
      include_numbers: true,
      stopwords: ["질량", "kg"],
    },
    expect.any(AbortSignal),
  );
});

it.each([
  { structure_revision: 5 },
  { segment_revisions: { s1: 3 } },
  { segment_revisions: { s1: 2, missing: 1 } },
  { source_sha256: "other" },
  { result_sha256: "other" },
  { run_id: "other" },
  { complete: false },
] as Partial<TermStatistics>[])(
  "현재 저장본과 다른 결과를 거부한다: %j",
  async (change) => {
    vi.mocked(api.termStatistics).mockResolvedValueOnce({
      ...report,
      ...change,
    });
    show();
    fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "저장본이 바뀌었습니다",
    );
    expect(
      screen.queryByRole("button", { name: "분석 JSON" }),
    ).not.toBeInTheDocument();
  },
);

it("진행 중 중복 요청을 막고 편집을 시작하면 취소하여 늦은 결과를 버린다", async () => {
  let resolve!: (value: TermStatistics) => void;
  vi.mocked(api.termStatistics).mockReturnValue(
    new Promise((r) => {
      resolve = r;
    }),
  );
  const view = show();
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  expect(screen.getByRole("button", { name: "Kiwi 분석 중…" })).toBeDisabled();
  const signal = vi.mocked(api.termStatistics).mock.calls[0][2]!;
  view.rerender(
    <TermStatisticsPanel context={context} transcript={transcript} disabled />,
  );
  expect(signal.aborted).toBe(true);
  await act(async () => {
    resolve(report);
  });
  expect(screen.queryByText(/분석 2발화/)).not.toBeInTheDocument();
  expect(screen.getByText(/편집 내용을 저장한 뒤/)).toBeInTheDocument();
  expect(api.termStatistics).toHaveBeenCalledTimes(1);
});

it("오류는 표시하고 재실행할 수 있으며 단축키로 실행하지 않는다", async () => {
  vi.mocked(api.termStatistics).mockRejectedValueOnce(
    new Error("다른 용어 분석이 진행 중입니다."),
  );
  show();
  fireEvent.keyDown(document, { key: "z", ctrlKey: true });
  expect(api.termStatistics).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("다른 용어 분석");
  await analyze();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("검토 완료 발화가 없는 경우와 모든 용어가 제외된 경우를 구분한다", async () => {
  vi.mocked(api.termStatistics).mockResolvedValueOnce({
    ...report,
    counts: { ...report.counts, analyzed: 0 },
    terms: [],
    speakers: [],
    included_tokens: 0,
    unique_terms: 0,
  });
  show();
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  expect(
    await screen.findByText(/검토 완료된 발화가 없습니다/),
  ).toBeInTheDocument();
  vi.mocked(api.termStatistics).mockResolvedValueOnce({
    ...report,
    included_tokens: 0,
    terms: [],
    unique_terms: 0,
  });
  await analyze();
  expect(screen.getByText("조건에 맞는 용어가 없습니다.")).toBeInTheDocument();
  expect(screen.getByText(/포함 형태소 0개 × 1,000/)).toBeInTheDocument();
});

it("너무 긴 제외어는 서버 요청 전에 검증한다", () => {
  show();
  fireEvent.change(screen.getByLabelText("제외어 (한 줄에 하나)"), {
    target: { value: "가".repeat(61) },
  });
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  expect(screen.getByRole("alert")).toHaveTextContent("최대 100개");
  expect(api.termStatistics).not.toHaveBeenCalled();
});

it("화면은 50개씩 표시하고 JSON은 전체 결과·설정·버전을 내보낸다", async () => {
  const many = {
    ...report,
    terms: Array.from({ length: 51 }, (_, i) => ({
      ...mass,
      term: `용어${i}`,
    })),
  };
  vi.mocked(api.termStatistics).mockResolvedValueOnce(many);
  const create = vi.fn().mockReturnValue("blob:terms");
  const revoke = vi.fn();
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});
  vi.stubGlobal("URL", { createObjectURL: create, revokeObjectURL: revoke });
  const view = show();
  await analyze();
  expect(screen.queryByText("용어50")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "용어 더 보기" }));
  expect(screen.getByText("용어50")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "분석 JSON" }));
  const blob = create.mock.calls[0][0] as Blob;
  const text = await new Promise<string>((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.readAsText(blob);
  });
  expect(JSON.parse(text)).toEqual(many);
  expect(click).toHaveBeenCalledTimes(1);
  view.unmount();
  expect(revoke).toHaveBeenCalledWith("blob:terms");
  click.mockRestore();
});

it("CSV에 화자별 빈도·분모를 포함하고 수식·따옴표를 안전하게 출력한다", () => {
  const csv = termCSV({
    ...report,
    terms: [{ ...mass, term: '=SUM(1,"2")' }],
    speakers: [{ ...report.speakers[0], speaker: "=화자" }],
  });
  expect(csv.startsWith("\uFEFF")).toBe(true);
  expect(csv).toContain('"\'=SUM(1,""2"")"');
  expect(csv).toContain('"화자","\'=화자","질량","NNG","2","1","666.667","3"');
  expect(report.speakers[0].speaker).toBe("화자 A");
});

it("TF-IDF 문서 단위 설정을 전달하고 단위 변경 시 이전 분석을 지운다", async () => {
  show();
  await analyze();
  fireEvent.change(screen.getByLabelText("TF-IDF 문서 단위"), {
    target: { value: "speaker" },
  });
  expect(screen.queryByText(/분석 2발화/)).not.toBeInTheDocument();
  vi.mocked(api.termStatistics).mockResolvedValueOnce({
    ...report,
    tfidf: { ...report.tfidf, document_unit: "speaker" },
  });
  await analyze();
  expect(api.termStatistics).toHaveBeenLastCalledWith(
    context,
    { ...report.options, tfidf_unit: "speaker" },
    expect.any(AbortSignal),
  );
});

it("요청과 다른 TF-IDF 문서 단위 응답은 표시·내보내기를 거절한다", async () => {
  vi.mocked(api.termStatistics).mockResolvedValueOnce({
    ...report,
    tfidf: { ...report.tfidf, document_unit: "speaker" },
  });
  show();
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "저장본이 바뀌었습니다",
  );
  expect(
    screen.queryByRole("button", { name: "TF-IDF CSV" }),
  ).not.toBeInTheDocument();
});

it("TF-IDF CSV는 표시 범위와 무관하게 전체·모든 문서 점수와 계산 설정을 담는다", () => {
  const changed = structuredClone(report);
  changed.tfidf.documents[0].label = '=화자,"검증"';
  const csv = tfidfCSV(changed);
  expect(csv.startsWith("\uFEFF")).toBe(true);
  expect(csv).toContain('"전체 평균"');
  expect(csv).toContain('"\'=화자,""검증"""');
  expect(csv).toContain('"s2"');
  expect(csv).toContain('"ln((1+N)/(1+df))+1","l2","mean_over_all_documents"');
  expect(report.tfidf.documents[0].label).toBe("검토 발화 1 · 화자 A");
});

it("TF-IDF CSV 버튼이 별도 파일명과 전체 분석 CSV를 만든다", async () => {
  const create = vi.fn().mockReturnValue("blob:tfidf");
  vi.stubGlobal("URL", { createObjectURL: create, revokeObjectURL: vi.fn() });
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(function (this: HTMLAnchorElement) {
      expect(this.download).toBe("sciencetalk-tfidf-r.csv");
    });
  show();
  await analyze();
  fireEvent.click(screen.getByRole("button", { name: "TF-IDF CSV" }));
  const text = await new Promise<string>((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.readAsText(create.mock.calls[0][0]);
  });
  expect(text).toContain('"전체 평균"');
  expect(text).toContain('"s1"');
  expect(text).toContain('"s2"');
  expect(click).toHaveBeenCalledTimes(1);
  click.mockRestore();
});

it("모든 용어가 제외돼도 TF-IDF CSV에 문서 수·빈 문서·참조를 남긴다", () => {
  const empty = structuredClone(report);
  empty.tfidf.nonempty_document_count = 0;
  empty.tfidf.terms = [];
  empty.tfidf.documents = empty.tfidf.documents.map((d) => ({
    ...d,
    terms: [],
    included_tokens: 0,
  }));
  const csv = tfidfCSV(empty);
  expect(csv).toContain('"전체 평균","","전체 평균","utterance","2","2"');
  expect(csv).toContain('"문서","s1"');
  expect(csv).toContain('"문서","s2"');
  expect(csv).not.toContain('"질량"');
});
