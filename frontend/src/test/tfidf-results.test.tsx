import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import TfidfResults from "../components/TfidfResults";
import type { TfidfAnalysis } from "../types/term-statistics";

afterEach(cleanup);
const term = {
  term: "질량",
  pos: "NNG",
  count: 3,
  document_frequency: 2,
  idf: 1,
  score: 0.65,
};
const data: TfidfAnalysis = {
  document_unit: "utterance",
  document_count: 2,
  nonempty_document_count: 2,
  vocabulary_size: 1,
  terms: [term],
  documents: [
    {
      id: "a",
      label: "검토 발화 1 · A",
      segment_ids: ["a"],
      included_tokens: 3,
      terms: [{ ...term, count: 2, score: 0.8 }],
    },
    {
      id: "b",
      label: "검토 발화 2 · B",
      segment_ids: ["b"],
      included_tokens: 2,
      terms: [{ ...term, count: 1, score: 0.5 }],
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
};

it("전체 평균과 문서별 점수·원래 전체 문서 기준 IDF를 구분한다", () => {
  render(<TfidfResults analysis={data} />);
  const table = screen.getByRole("table", { name: /전체 평균 TF-IDF/ });
  expect(within(table).getByText("0.65000000")).toBeInTheDocument();
  expect(within(table).getByText("2 / 2")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("핵심 용어 범위"), {
    target: { value: "a" },
  });
  expect(screen.getByText("0.80000000")).toBeInTheDocument();
  expect(screen.getByText(/선택 문서의 포함 형태소 3개/)).toHaveTextContent(
    "IDF는 전체 2문서 기준",
  );
});

it("화자 단위와 단일 문서의 한계를 표시한다", () => {
  render(
    <TfidfResults
      analysis={{
        ...data,
        document_unit: "speaker",
        document_count: 1,
        nonempty_document_count: 1,
      }}
    />,
  );
  expect(screen.getByText(/문서 단위: 저장된 화자/)).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent(
    "문서가 1개라 문서 간 특이성을 비교할 수 없습니다",
  );
  expect(
    screen.getByText(/과학적 중요도·정답·확률 점수가 아닙니다/),
  ).toBeInTheDocument();
});

it("대상 없음과 필터 후 빈 문서를 명확히 표시한다", () => {
  const view = render(
    <TfidfResults
      analysis={{
        ...data,
        document_count: 0,
        nonempty_document_count: 0,
        documents: [],
        terms: [],
      }}
    />,
  );
  expect(
    screen.getByText("분석할 검토 완료 문서가 없습니다."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
  view.rerender(
    <TfidfResults
      analysis={{
        ...data,
        nonempty_document_count: 0,
        terms: [],
        documents: [{ ...data.documents[0], terms: [], included_tokens: 0 }],
      }}
    />,
  );
  expect(screen.getByText(/용어 없는 문서 2개/)).toBeInTheDocument();
  expect(
    screen.getByText("TF-IDF로 표시할 용어가 없습니다."),
  ).toBeInTheDocument();
});

it("문서 선택과 품사/용어 검색은 점수를 재계산하지 않는다", () => {
  const before = structuredClone(data);
  render(<TfidfResults analysis={data} />);
  fireEvent.change(screen.getByLabelText("핵심 용어 검색"), {
    target: { value: "없는용어" },
  });
  expect(
    screen.getByText("TF-IDF로 표시할 용어가 없습니다."),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("핵심 용어 검색"), {
    target: { value: "nng" },
  });
  expect(screen.getByText("0.65000000")).toBeInTheDocument();
  expect(data).toEqual(before);
});

it("핵심 용어는 50개씩 표시하고 검색 후 표시 수를 초기화한다", () => {
  render(
    <TfidfResults
      analysis={{
        ...data,
        terms: Array.from({ length: 51 }, (_, i) => ({
          ...term,
          term: `용어${i}`,
        })),
      }}
    />,
  );
  expect(screen.queryByText("용어50")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "핵심 용어 더 보기" }));
  expect(screen.getByText("용어50")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("핵심 용어 검색"), {
    target: { value: "용어" },
  });
  expect(screen.queryByText("용어50")).not.toBeInTheDocument();
});
