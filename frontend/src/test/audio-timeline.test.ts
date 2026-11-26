import { describe, expect, it } from "vitest";
import {
  abRange,
  inputSeconds,
  waveformWindow,
  draggedRange,
  pointerSeconds,
  followedWaveformWindow,
} from "../services/audio-timeline";

describe("A/B 시간과 확대 파형의 원본 좌표", () => {
  it("커서가 표시 범위 안에 있으면 고정하고 밖으로 나갈 때만 이동한다", () => {
    expect(followedWaveformWindow(10, 4, 0, 2.4).start).toBe(0);
    expect(followedWaveformWindow(10, 4, 0, 2.5).start).toBe(1.25);
    expect(followedWaveformWindow(10, 4, 1.25, 2.8).start).toBe(1.25);
    expect(followedWaveformWindow(10, 4, 1.25, 7.5).start).toBe(6.25);
    expect(followedWaveformWindow(10, 4, 6.25, 1.5).start).toBe(0.25);
  });
  it("파일 시작·끝과 미세한 길이 차이는 제한하고 전체 파형에서는 이동하지 않는다", () => {
    expect(followedWaveformWindow(10, 4, 7.5, 0).start).toBe(0);
    expect(followedWaveformWindow(10, 4, 0, 10).start).toBe(7.5);
    expect(followedWaveformWindow(10, 4, 7.5, 10).start).toBe(7.5);
    expect(followedWaveformWindow(10, 1, 0, 6.5).start).toBe(0);
    expect(followedWaveformWindow(10, 4, 5, NaN).start).toBe(5);
    const last = followedWaveformWindow(9.817914, 16, 0, 9.817915);
    expect(last.end).toBeCloseTo(9.817914, 7);
    expect(
      followedWaveformWindow(9.817914, 16, last.start, 9.817915).start,
    ).toBe(last.start);
  });
  it("화면 밖 포인터는 표시 구간 끝으로 제한하고 잘못된 좌표는 무시한다", () => {
    expect(pointerSeconds(50, 100, 500, { start: 6, end: 8 })).toBe(6);
    expect(pointerSeconds(700, 100, 500, { start: 6, end: 8 })).toBe(8);
    expect(pointerSeconds(200, 100, 0, { start: 6, end: 8 })).toBeNull();
    expect(pointerSeconds(NaN, 100, 500, { start: 6, end: 8 })).toBeNull();
  });
  it("드래그 시각은 밀리초로 제한하되 실제 길이를 넘도록 반올림하지 않는다", () => {
    expect(draggedRange("new", 10, 0, null, 9.817914)).toEqual({
      start: 0,
      end: 9.817,
    });
    expect(draggedRange("new", 1, 1.099, null, 10)).toBeNull();
    expect(draggedRange("A", 0, 0, null, 10)).toBeNull();
    expect(draggedRange("B", 0, Infinity, { start: 0, end: 1 }, 10)).toBeNull();
  });
  it.each([
    ["", "2"],
    ["1", ""],
    ["-1", "2"],
    ["2", "1"],
    ["1", "1"],
    ["1", "1.09"],
    ["0", "10.001"],
    ["NaN", "2"],
    ["1", "Infinity"],
  ])("유효하지 않은 A=%s B=%s는 재생 범위로 쓰지 않는다", (a, b) => {
    expect(abRange(a, b, 10)).toBeNull();
  });
  it("최소 범위와 파일 끝을 허용하며 현재 위치는 파일 길이 밖으로 반올림하지 않는다", () => {
    expect(abRange("9.9", "10", 10)).toEqual({ start: 9.9, end: 10 });
    expect(inputSeconds(9.817914)).toBe("9.817");
    expect(abRange("0", "10", NaN)).toBeNull();
  });
  it("확대와 이동 범위가 음성 시작/끝을 벗어나지 않는다", () => {
    expect(waveformWindow(100, 4, -10)).toMatchObject({ start: 0, end: 25 });
    expect(waveformWindow(100, 4, 99)).toMatchObject({ start: 75, end: 100 });
    expect(waveformWindow(100, 32, 0).zoom).toBe(16);
    expect(waveformWindow(100, 0, 30)).toMatchObject({
      start: 0,
      end: 100,
      zoom: 1,
    });
  });
});
