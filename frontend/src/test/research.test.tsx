import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ResearchExplorer from "../components/ResearchExplorer";
import TermStatisticsPanel from "../components/TermStatisticsPanel";
import TranscriptEditor from "../components/TranscriptEditor";
import { similarUtterances } from "../services/research";
import { cooccurrenceCSV, topicsCSV } from "../services/term-export";
import { api } from "../services/api";
import {
  researchReport as report,
  researchTranscript as transcript,
} from "./research-fixture";

vi.mock("../services/api", () => ({
  api: { termStatistics: vi.fn(), runHistory: vi.fn() },
}));
beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  vi.mocked(api.termStatistics).mockResolvedValue(structuredClone(report));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const context = { project_id: "p", job_id: "j", run_id: "r" };
function explorer(extra = {}) {
  return render(
    <ResearchExplorer
      result={report}
      transcript={transcript}
      focus={null}
      {...extra}
    />,
  );
}
function view(name: string) {
  fireEvent.change(screen.getByLabelText("연구 분석 보기"), {
    target: { value: name },
  });
}

it("UTF-16 위치로 이모지 뒤 실제 표기를 강조하고 원문은 보존한다", () => {
  const before = structuredClone(transcript);
  const page = explorer();
  expect(screen.getByRole("status")).toHaveTextContent("문맥 3회 · 2발화");
  expect(
    [...page.container.querySelectorAll("mark")].map((n) => n.textContent),
  ).toEqual(["질량", "질량", "질량"]);
  expect(page.container.textContent).toContain("😀 질량 질량 속도");
  expect(transcript).toEqual(before);
});

it("길이 0인 분석 형태소는 위치 없음으로 알리고 원문 강조를 꾸미지 않는다", () => {
  const result = structuredClone(report);
  result.evidence[0].spans = result.evidence[0].spans.filter(
    (t) => t.term !== "질량",
  );
  result.evidence[0].unlocated = [{ term: "질량", pos: "NNG", count: 2 }];
  const page = explorer({ result });
  expect(
    screen.getByText(/표기 위치 없는 분석 형태소 2회/),
  ).toBeInTheDocument();
  expect(page.container.querySelectorAll("mark")).toHaveLength(1);
  expect(page.container.querySelector("mark")).toHaveTextContent("질량");
});

it("문맥의 화자 필터·발화 보기·현재 저장 시각 듣기를 연결한다", () => {
  const navigate = vi.fn(),
    play = vi.fn();
  explorer({ onNavigate: navigate, onPlay: play });
  fireEvent.change(screen.getByLabelText("문맥 화자"), {
    target: { value: "B" },
  });
  expect(screen.getByRole("status")).toHaveTextContent("문맥 1회 · 1발화");
  fireEvent.click(screen.getByRole("button", { name: "발화 보기" }));
  fireEvent.click(screen.getByRole("button", { name: "구간 듣기" }));
  expect(navigate).toHaveBeenCalledWith("b");
  expect(play).toHaveBeenCalledWith({ start_ms: 1000, end_ms: 2000 });
});

it("시각이 없으면 듣기를 차단하고 단축키로 동작하지 않는다", () => {
  const play = vi.fn(),
    navigate = vi.fn();
  explorer({ onPlay: play, onNavigate: navigate });
  fireEvent.change(screen.getByLabelText("문맥 용어"), {
    target: { value: '["고립","NNG"]' },
  });
  expect(screen.getByRole("button", { name: "구간 듣기" })).toBeDisabled();
  fireEvent.keyDown(document, { key: "z", ctrlKey: true });
  expect(play).not.toHaveBeenCalled();
  expect(navigate).not.toHaveBeenCalled();
});

it("유사 발화는 자신·공통 용어 없는 문서를 제외하고 코사인 점수를 표시한다", () => {
  explorer();
  view("similar");
  expect(screen.getByText(/유사도 0.480000/)).toBeInTheDocument();
  expect(
    screen.getByText(/문장 의미나 정답 유사도가 아닙니다/),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("기준 발화"), {
    target: { value: "c" },
  });
  expect(
    screen.getByText("공유 용어가 있는 다른 발화가 없습니다."),
  ).toBeInTheDocument();
});

it("동시출현 쌍에서 두 용어가 함께 있는 발화의 문맥으로 이동한다", () => {
  explorer();
  view("cooccurrence");
  expect(screen.getByText("0.500000")).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "질량 (NNG) · 속도 (NNG) 문맥" }),
  );
  expect(screen.getByRole("status")).toHaveTextContent("문맥 2회 · 1발화");
  fireEvent.click(screen.getByRole("button", { name: "조건 해제" }));
  expect(screen.getByRole("status")).toHaveTextContent("문맥 3회 · 2발화");
});

it("동시출현 어휘 제한과 검색 결과 없음이 보인다", () => {
  explorer({
    result: {
      ...report,
      cooccurrence: {
        ...report.cooccurrence,
        vocabulary_limited: true,
        selected_vocabulary: 100,
        eligible_vocabulary: 101,
      },
    },
  });
  view("cooccurrence");
  expect(screen.getByText(/상위 100개로 제한됨/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("동시출현 용어 검색"), {
    target: { value: "없는용어" },
  });
  expect(
    screen.getByText("조건에 맞는 동시출현 쌍이 없습니다."),
  ).toBeInTheDocument();
});

it.each(["disabled", "insufficient", "limited"] as const)(
  "토픽 %s 상태를 가짜 결과 없이 표시한다",
  (status) => {
    explorer({
      result: {
        ...report,
        topic_model: {
          ...report.topic_model,
          status,
          reason: "분석 조건 확인",
        },
      },
    });
    view("topics");
    expect(screen.getByRole("status")).toHaveTextContent("분석 조건 확인");
    expect(screen.queryByLabelText("탐색 토픽")).not.toBeInTheDocument();
  },
);

function readyReport() {
  const result = structuredClone(report);
  result.topic_model = {
    ...result.topic_model,
    requested_topics: 2,
    status: "ready",
    reason: "",
    document_count: 2,
    vocabulary_size: 4,
    library_version: "1.9.1",
    iterations: 10,
    topics: [0, 1].map((id) => ({
      id,
      share: 0.5,
      terms_limited: false,
      terms: [{ term: id ? "에너지" : "질량", pos: "NNG", weight: 0.5 }],
    })),
    documents: [
      { id: "a", label: "문서 A", segment_ids: ["a"], weights: [0.8, 0.2] },
      { id: "b", label: "문서 B", segment_ids: ["b"], weights: [0.2, 0.8] },
    ],
  };
  return result;
}

it("로컬 토픽 비중·문서 탐색과 용어 문맥 연결을 제공한다", () => {
  explorer({ result: readyReport() });
  view("topics");
  expect(screen.getByText(/scikit-learn 1.9.1/)).toBeInTheDocument();
  expect(screen.getByText(/과학 개념·정답 분류가 아니며/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "질량 · NNG" }));
  expect(screen.getByRole("status")).toHaveTextContent("문맥 3회 · 2발화");
});

it("빈 벡터·서로 다른 품사/대소문자는 유사도로 묶지 않는다", () => {
  const docs = [
    {
      ...report.similarity.documents[0],
      terms: [
        {
          ...report.similarity.documents[0].terms[0],
          term: "Kg",
          pos: "SL",
          score: 1,
        },
      ],
    },
    {
      ...report.similarity.documents[1],
      terms: [
        {
          ...report.similarity.documents[1].terms[0],
          term: "kg",
          pos: "SL",
          score: 1,
        },
      ],
    },
    { ...report.similarity.documents[2], terms: [] },
  ];
  expect(similarUtterances(docs, "a")).toEqual([]);
  expect(similarUtterances(docs, "c")).toEqual([]);
  expect(similarUtterances(docs, "missing")).toEqual([]);
});

it("유사도 계산은 전달된 벡터를 바꾸지 않고 동일 문서에 1을 준다", () => {
  const docs = structuredClone(report.similarity.documents);
  docs[1].terms = structuredClone(docs[0].terms);
  const before = structuredClone(docs);
  expect(similarUtterances(docs, "a")[0]).toEqual({ id: "b", score: 1 });
  expect(docs).toEqual(before);
});

it("동시출현·토픽 CSV에 분모·설정·모든 문서와 수식 보호를 담는다", () => {
  const co = cooccurrenceCSV(report);
  expect(co).toContain(
    '"질량","NNG","속도","NNG","1","2","1","0.5","4","4","3"',
  );
  const result = readyReport();
  result.topic_model.documents[0].label = "=주의";
  const csv = topicsCSV(result);
  expect(csv).toContain('"\'=주의"');
  expect(csv).toContain('"문서 B"');
  expect(csv).toContain('"1.9.1","0","10","4"');
  expect(topicsCSV(report)).toContain('"disabled"');
});

it("빈도 용어 클릭으로 문맥을 열고 요청에 토픽 수를 전달한다", async () => {
  render(
    <TermStatisticsPanel
      context={context}
      transcript={transcript}
      disabled={false}
    />,
  );
  expect(api.termStatistics).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  const table = await screen.findByRole("table", { name: /전체 용어 빈도/ });
  fireEvent.click(within(table).getByRole("button", { name: "질량" }));
  expect(screen.getByText("문맥 3회 · 2발화")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("LDA 토픽 수"), {
    target: { value: "2" },
  });
  const response = readyReport();
  vi.mocked(api.termStatistics).mockResolvedValueOnce(response);
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  await screen.findByRole("table", { name: /전체 용어 빈도/ });
  expect(api.termStatistics).toHaveBeenLastCalledWith(
    context,
    { ...report.options, topic_count: 2 },
    expect.any(AbortSignal),
  );
});

it("다른 토픽 설정의 응답은 표시하지 않는다", async () => {
  vi.mocked(api.termStatistics).mockResolvedValueOnce(readyReport());
  render(
    <TermStatisticsPanel
      context={context}
      transcript={transcript}
      disabled={false}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "저장본이 바뀌었습니다",
  );
});

it("편집기에서 분석 문맥의 발화 보기로 이동해도 저장본을 바꾸지 않는다", async () => {
  const before = structuredClone(transcript);
  render(
    <TranscriptEditor
      transcript={transcript}
      setTranscript={vi.fn()}
      context={context}
      draftScope="research"
      onClose={() => {}}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "검토 완료본 분석" }));
  await screen.findByRole("table", { name: /전체 용어 빈도/ });
  view("context");
  fireEvent.change(screen.getByLabelText("문맥 화자"), {
    target: { value: "B" },
  });
  fireEvent.click(screen.getByRole("button", { name: "발화 보기" }));
  expect(screen.getByLabelText("전사문")).toHaveValue("질량 에너지");
  expect(transcript).toEqual(before);
});
