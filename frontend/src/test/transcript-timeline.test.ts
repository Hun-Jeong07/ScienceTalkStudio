import { describe, expect, it, vi } from "vitest";
import {
  currentSegment,
  transcriptTimeline,
  followTranscriptRow,
} from "../services/transcript-timeline";

describe("재생 시각과 전사 구간", () => {
  const ranges = [
    { id: "second", start_ms: 6000, end_ms: 9000 },
    { id: "first", start_ms: 1000, end_ms: 2000 },
    { id: "unknown", start_ms: null, end_ms: null },
    { id: "zero", start_ms: 1, end_ms: 1 },
    { id: "reverse", start_ms: 5, end_ms: 1 },
    { id: "nan", start_ms: NaN, end_ms: 5000 },
  ];
  it("원본을 변경하지 않고 유효한 구간만 시간순으로 조회한다", () => {
    const index = transcriptTimeline(ranges);
    expect(index.map((s) => s.id)).toEqual(["first", "second"]);
    expect(ranges[0].id).toBe("second");
    expect(currentSegment(index, 1)).toBe("first");
    expect(currentSegment(index, 1.999)).toBe("first");
    expect(currentSegment(index, 2)).toBeNull();
    expect(currentSegment(index, 5)).toBeNull();
    expect(currentSegment(index, 6)).toBe("second");
    expect(currentSegment(index, 9)).toBeNull();
    expect(currentSegment(index, -1)).toBeNull();
    expect(currentSegment(index, NaN)).toBeNull();
    expect(currentSegment([], 1)).toBeNull();
  });
  it("겹치면 늦게 시작한 발화, 같은 시작이면 원래 순서로 선택하고 이전 긴 발화로 복귀한다", () => {
    const index = transcriptTimeline([
      { id: "long", start_ms: 0, end_ms: 10000 },
      { id: "early", start_ms: 4000, end_ms: 6000 },
      { id: "tie", start_ms: 4000, end_ms: 5000 },
    ]);
    expect(currentSegment(index, 3)).toBe("long");
    expect(currentSegment(index, 4.5)).toBe("early");
    expect(currentSegment(index, 6)).toBe("long");
    expect(currentSegment(index, 10)).toBeNull();
  });
  it("긴 전사문과 뒤로 탐색에서도 위치에 맞는 발화를 찾는다", () => {
    const index = transcriptTimeline(
      Array.from({ length: 10000 }, (_, i) => ({
        id: String(i),
        start_ms: i * 1000,
        end_ms: i * 1000 + 700,
      })),
    );
    expect(currentSegment(index, 9999.6)).toBe("9999");
    expect(currentSegment(index, 9999.8)).toBeNull();
    expect(currentSegment(index, 0.1)).toBe("0");
  });
});

function rect(top: number, height: number) {
  return {
    top,
    bottom: top + height,
    height,
    left: 0,
    right: 100,
    width: 100,
    x: 0,
    y: top,
    toJSON: () => ({}),
  };
}
describe("목록 안에서 현재 발화 따라가기", () => {
  function fixture(top: number, height = 50) {
    const list = document.createElement("div"),
      row = document.createElement("button");
    Object.defineProperties(list, {
      clientHeight: { value: 100 },
      scrollHeight: { value: 1000 },
      scrollTo: { value: vi.fn() },
    });
    list.scrollTop = 100;
    list.getBoundingClientRect = () => rect(100, 100);
    row.getBoundingClientRect = () => rect(top, height);
    return { list, row };
  }
  it("화면 안이면 움직이지 않고 아래/위 발화를 목록 중앙으로 옮긴다", () => {
    const { list, row } = fixture(120);
    followTranscriptRow(list, row);
    expect(list.scrollTo).not.toHaveBeenCalled();
    row.getBoundingClientRect = () => rect(500, 50);
    followTranscriptRow(list, row);
    expect(list.scrollTo).toHaveBeenLastCalledWith({
      top: 475,
      behavior: "auto",
    });
    row.getBoundingClientRect = () => rect(80, 40);
    followTranscriptRow(list, row);
    expect(list.scrollTo).toHaveBeenLastCalledWith({
      top: 50,
      behavior: "auto",
    });
  });
  it("아주 긴 발화는 위를 맞추며 목록의 스크롤 끝을 넘지 않는다", () => {
    const { list, row } = fixture(500, 200);
    followTranscriptRow(list, row);
    expect(list.scrollTo).toHaveBeenLastCalledWith({
      top: 500,
      behavior: "auto",
    });
    row.getBoundingClientRect = () => rect(5000, 40);
    followTranscriptRow(list, row);
    expect(list.scrollTo).toHaveBeenLastCalledWith({
      top: 900,
      behavior: "auto",
    });
  });
});
