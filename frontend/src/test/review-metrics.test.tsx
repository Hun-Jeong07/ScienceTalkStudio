import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { Segment } from "../types";
import { reviewMetrics } from "../services/review-metrics";
import ReviewSummary from "../components/ReviewSummary";

afterEach(cleanup);
function segment(
  a: number | null = 0,
  b: number | null = 1000,
  changes: Partial<Segment> = {},
): Segment {
  return {
    id: "s",
    start_ms: a,
    end_ms: b,
    text: "원문",
    original_text: "원문",
    speaker: "화자",
    status: "NEEDS_REVIEW",
    agreement: "SINGLE_PROVIDER",
    revision: 1,
    reviewed_by: null,
    candidates: [],
    reasons: [],
    ...changes,
  };
}
it("발화 수와 겹침을 제거한 시간 범위의 분모를 구분한다", () => {
  const data = [
    segment(0, 1000, { status: "REVIEWED" }),
    segment(500, 1500, { status: "REVIEWED", text: "수정" }),
    segment(1000, 2000, { status: "UNRESOLVED" }),
    segment(null, null, { manually_added: true }),
  ];
  const before = structuredClone(data);
  const m = reviewMetrics(data, 4);
  expect(m.reviewed_fraction).toBe(0.5);
  expect(m.time.reviewed_coverage_fraction).toBe(0.375);
  expect(m.time.transcript_covered_ms).toBe(2000);
  expect(m.time.overlap_ms).toBe(1000);
  expect(m.time.unknown_or_invalid_time_count).toBe(1);
  expect(data).toEqual(before);
  render(<ReviewSummary segments={data} durationSeconds={4} />);
  expect(screen.getByText(/37.5% · 1.5초 \/ 4.0초/)).toBeInTheDocument();
  expect(screen.getByLabelText("연구자 확인율")).toHaveAttribute("value", "2");
  expect(
    screen.getByText(/전사 정확도나 자동 검증 통과율이 아닙니다/),
  ).toBeInTheDocument();
});
it("삼중 겹침과 경계가 붙은 발화도 중복을 제거한다", () => {
  const m = reviewMetrics(
    [segment(0, 500), segment(100, 400), segment(200, 300), segment(500, 1000)],
    1,
  );
  expect(m.time.transcript_covered_ms).toBe(1000);
  expect(m.time.overlap_ms).toBe(300);
});
it("빈 텍스트·범위 오류는 시간에서 제외하며 조각 시각을 구분한다", () => {
  const m = reviewMetrics(
    [
      segment(0, 1000, { text: " ", status: "REVIEWED" }),
      segment(-1, 100),
      segment(0, 3000),
      segment(100, 200, { timestamp_source: "chunk" }),
    ],
    2,
  );
  expect(m.empty_text_count).toBe(1);
  expect(m.time.transcript_covered_ms).toBe(100);
  expect(m.time.unknown_or_invalid_time_count).toBe(2);
  expect(m.time.coarse_timed_count).toBe(1);
  expect(m.time.reviewed_covered_ms).toBe(0);
});
it("빈 목록·길이 미상에서는 비율을 만들지 않고 progress 최대를 유효하게 유지한다", () => {
  expect(reviewMetrics([], NaN).reviewed_fraction).toBeNull();
  expect(
    reviewMetrics([segment()], NaN).time.reviewed_coverage_fraction,
  ).toBeNull();
  render(<ReviewSummary segments={[]} />);
  expect(screen.getByLabelText("연구자 확인율")).toHaveAttribute("max", "1");
  expect(screen.getByText(/원본 길이 미상/)).toBeInTheDocument();
});
it("AI 합의는 연구자 확인으로 세지 않는다", () => {
  expect(
    reviewMetrics([segment(0, 1000, { agreement: "AGREED" })], 1).statuses
      .REVIEWED,
  ).toBe(0);
});
