import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import TranscriptEditor from "../components/TranscriptEditor";
import { api } from "../services/api";
import type { Transcript } from "../types";
import { pointerFixture } from "./pointer-fixture";
import { useState } from "react";

vi.mock("../services/api", () => ({
  api: {
    originalAudio: vi.fn(),
    waveform: vi.fn(),
    splitSegment: vi.fn(),
    mergeSegments: vi.fn(),
    undoStructure: vi.fn(),
    redoStructure: vi.fn(),
    audioCoverage: vi.fn(),
    insertSegment: vi.fn(),
    deleteSegment: vi.fn(),
    deletedSegments: vi.fn(),
    restoreSegment: vi.fn(),
    downloadRun: vi.fn(),
  },
}));
const bytes = new Uint8Array([82, 73, 70, 70]);
const context = { project_id: "p1", job_id: "j1", run_id: "r1" };
const base = {
  speaker: "화자 미지정",
  original_text: "원문",
  candidates: [{ provider: "Cloudflare", text: "원문" }],
  agreement: "SINGLE_PROVIDER" as const,
  status: "NEEDS_REVIEW" as const,
  revision: 1,
  reviewed_by: null,
  reasons: [],
  timestamp_source: "provider",
};
const transcript: Transcript = {
  id: "r1",
  ...context,
  title: "synthetic.wav",
  mode: "live",
  source: {
    provider: "cloudflare",
    model: "test",
    source_sha256: bytesToHex(sha256(bytes)),
    result_sha256: "source-result",
  },
  audio: { format: "wav", duration_seconds: 10, size_bytes: 4 },
  segments: [
    { ...base, id: "s1", text: "첫째 발화", start_ms: 1000, end_ms: 2000 },
    { ...base, id: "s2", text: "둘째 발화", start_ms: 6000, end_ms: 9000 },
    { ...base, id: "s3", text: "시간 없는 발화", start_ms: null, end_ms: null },
  ],
  edits: [],
};
let current = 0,
  paused = true,
  ready = 0;
let play: ReturnType<typeof vi.spyOn>;
let restorePointer: (() => void) | undefined;
const response = () => "/__private_audio/p1/j1";
function open(writable = true, data = transcript) {
  return render(
    <TranscriptEditor
      transcript={{ ...data, writable }}
      context={context}
      setTranscript={() => {}}
      draftScope="firebase-u1-p1-j1-r1"
      onClose={() => {}}
    />,
  );
}
function element() {
  return document.querySelector("audio")!;
}
async function clickRow(text: string) {
  fireEvent.click(screen.getByRole("button", { name: new RegExp(text) }));
  await waitFor(() => expect(play).toHaveBeenCalled());
}
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  current = 0;
  paused = true;
  ready = 0;
  vi.mocked(api.originalAudio).mockImplementation(async () => response());
  vi.mocked(api.waveform).mockResolvedValue({
    version: 1,
    source_sha256: transcript.source!.source_sha256,
    duration_seconds: 10,
    peaks: [0, 0.5, 1, 0],
  });
  const NativeURL = URL;
  vi.stubGlobal(
    "URL",
    class extends NativeURL {
      static createObjectURL = vi.fn(() => "blob:original-test");
      static revokeObjectURL = vi.fn();
    },
  );
  vi.stubGlobal(
    "requestAnimationFrame",
    vi.fn(() => 1),
  );
  vi.stubGlobal("cancelAnimationFrame", vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, "duration", "get").mockReturnValue(10);
  vi.spyOn(HTMLMediaElement.prototype, "readyState", "get").mockImplementation(
    () => ready,
  );
  vi.spyOn(HTMLMediaElement.prototype, "paused", "get").mockImplementation(
    () => paused,
  );
  vi.spyOn(HTMLMediaElement.prototype, "currentTime", "get").mockImplementation(
    () => current,
  );
  vi.spyOn(HTMLMediaElement.prototype, "currentTime", "set").mockImplementation(
    (value) => {
      current = value;
    },
  );
  vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(function (
    this: HTMLMediaElement,
  ) {
    if (this.getAttribute("src")) {
      ready = 1;
      queueMicrotask(() => this.dispatchEvent(new Event("loadedmetadata")));
    } else ready = 0;
  });
  play = vi
    .spyOn(HTMLMediaElement.prototype, "play")
    .mockImplementation(function (this: HTMLMediaElement) {
      if (paused) {
        paused = false;
        this.dispatchEvent(new Event("play"));
      }
      return Promise.resolve();
    });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (
    this: HTMLMediaElement,
  ) {
    paused = true;
    this.dispatchEvent(new Event("pause"));
  });
});
afterEach(() => {
  cleanup();
  restorePointer?.();
  restorePointer = undefined;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("원본과 구간 재생", () => {
  it("확대 파형은 재생 커서가 나갈 때만 이동하고 배율·현재 시각을 유지한다", async () => {
    open();
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    act(() => {
      current = 2.6;
      fireEvent.timeUpdate(element());
    });
    expect(seek).toHaveAttribute("min", "1.35");
    expect(seek).toHaveAttribute("max", "3.85");
    act(() => {
      current = 2.8;
      fireEvent.timeUpdate(element());
    });
    expect(seek).toHaveAttribute("min", "1.35");
    act(() => {
      current = 6.5;
      fireEvent.timeUpdate(element());
    });
    expect(seek).toHaveAttribute("min", "5.25");
    expect(seek).toHaveAttribute("max", "7.75");
    expect(screen.getByLabelText("파형 배율")).toHaveTextContent("4×");
    expect(current).toBe(6.5);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
    expect(api.waveform).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    expect(seek).toHaveAttribute("min", "0");
  });
  it("A/B 반복의 앞으로 이동과 뒤로 복귀를 파형 표시 범위도 따라간다", async () => {
    open();
    custom("1.5", "7.5");
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(1.5));
    act(() => {
      current = 6.5;
      fireEvent.timeUpdate(element());
    });
    expect(seek).toHaveAttribute("min", "5.25");
    act(() => {
      current = 7.6;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(1.5);
    expect(seek).toHaveAttribute("min", "0.25");
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      1.5,
    );
    expect(screen.getByRole("spinbutton", { name: "B 끝(초)" })).toHaveValue(
      7.5,
    );
    expect(
      screen.getByRole("button", { name: "A/B 반복 끄기" }),
    ).toHaveAttribute("aria-pressed", "true");
  });
  it("수동 표시 구간 이동은 파형 따라가기를 끄고 두 복귀 버튼이 다시 연결한다", async () => {
    open();
    await screen.findByRole("slider", { name: "파형에서 재생 위치 이동" });
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    const pan = screen.getByRole("slider", { name: "파형 표시 구간 이동" }),
      follow = screen.getByRole("button", { name: "파형 따라가기" });
    fireEvent.change(pan, { target: { value: "5" } });
    expect(follow).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    act(() => {
      current = 1.5;
      fireEvent.timeUpdate(element());
    });
    expect(pan).toHaveValue("5");
    fireEvent.click(follow);
    expect(pan).toHaveValue("0.25");
    fireEvent.change(pan, { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "재생 위치 보기" }));
    expect(pan).toHaveValue("0.25");
    expect(follow).toHaveAttribute("aria-pressed", "true");
    expect(current).toBe(1.5);
  });
  it("포인터를 잡은 동안에는 화면을 고정하고 취소와 A/B 드래그를 구분한다", async () => {
    restorePointer = pointerFixture();
    open();
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    const track = document.querySelector(".waveform-track")!;
    fireEvent.pointerDown(seek, { pointerId: 1, button: 0, clientX: 200 });
    act(() => {
      current = 2.6;
      fireEvent.timeUpdate(element());
    });
    expect(seek).toHaveAttribute("min", "0");
    fireEvent.pointerCancel(track, { pointerId: 1 });
    expect(seek).toHaveAttribute("min", "1.35");
    fireEvent.pointerDown(seek, { pointerId: 2, button: 0, clientX: 200 });
    fireEvent.pointerMove(track, { pointerId: 2, clientX: 350 });
    act(() => {
      current = 7;
      fireEvent.timeUpdate(element());
    });
    expect(seek).toHaveAttribute("min", "1.35");
    fireEvent.pointerUp(track, { pointerId: 2, clientX: 350 });
    expect(
      screen.getByRole("button", { name: "파형 따라가기" }),
    ).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      1.85,
    );
    expect(screen.getByRole("spinbutton", { name: "B 끝(초)" })).toHaveValue(
      2.6,
    );
    expect(current).toBe(7);
  });
  it("경계 키보드 조절과 전사 목록 수동 읽기는 독립적으로 따라가기를 제어한다", async () => {
    open();
    custom("1.5", "7.5");
    await screen.findByRole("slider", { name: "A 경계" });
    fireEvent.keyDown(screen.getByRole("slider", { name: "A 경계" }), {
      key: "ArrowRight",
    });
    const wave = screen.getByRole("button", { name: "파형 따라가기" }),
      list = screen.getByRole("button", { name: "재생 따라가기" });
    expect(wave).toHaveAttribute("aria-pressed", "false");
    expect(list).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(wave);
    fireEvent.wheel(screen.getByRole("region", { name: "전사문 목록" }));
    expect(wave).toHaveAttribute("aria-pressed", "true");
    expect(list).toHaveAttribute("aria-pressed", "false");
    expect(api.originalAudio).not.toHaveBeenCalled();
  });
  it("정지 뒤 늦게 도착한 재생 이벤트가 현재 발화를 되살리지 않는다", async () => {
    open();
    await clickRow("첫째 발화");
    expect(screen.getByRole("button", { name: /첫째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    fireEvent.play(element());
    expect(
      screen.getByRole("button", { name: /첫째 발화/ }),
    ).not.toHaveAttribute("aria-current");
    expect(screen.getByText("정지됨")).toBeInTheDocument();
  });
  it("원본 재생은 실제 시각으로 발화를 바꾸고 공백에서는 강조하지 않으며 편집 선택은 유지한다", async () => {
    open();
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    const first = () => screen.getByRole("button", { name: /첫째 발화/ });
    const second = () => screen.getByRole("button", { name: /둘째 발화/ });
    act(() => {
      current = 1.5;
      fireEvent.timeUpdate(element());
    });
    expect(first()).toHaveAttribute("aria-current", "true");
    act(() => {
      current = 2;
      fireEvent.timeUpdate(element());
    });
    expect(first()).not.toHaveAttribute("aria-current");
    act(() => {
      current = 6.5;
      fireEvent.timeUpdate(element());
    });
    expect(second()).toHaveAttribute("aria-current", "true");
    expect(first()).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("textbox", { name: "전사문" })).toHaveValue(
      "첫째 발화",
    );
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("일시 정지·탐색 위치도 강조하며 정지와 오류 후에는 강조를 지운다", async () => {
    open();
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    fireEvent.change(seek, { target: { value: "6.5" } });
    await waitFor(() => expect(current).toBe(6.5));
    const second = () => screen.getByRole("button", { name: /둘째 발화/ });
    expect(second()).toHaveAttribute("aria-current", "true");
    expect(second()).toHaveTextContent("현재 위치");
    await act(async () => {
      await element().play();
    });
    expect(second()).toHaveTextContent("재생 중");
    act(() => element().pause());
    expect(second()).toHaveTextContent("현재 위치");
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    act(() => {
      current = 0;
      fireEvent.seeking(element());
      fireEvent.seeked(element());
      fireEvent.timeUpdate(element());
    });
    expect(second()).not.toHaveAttribute("aria-current");
    act(() => {
      current = 6.5;
      fireEvent.seeking(element());
      fireEvent.seeked(element());
    });
    expect(second()).toHaveAttribute("aria-current", "true");
    fireEvent.error(element());
    expect(second()).not.toHaveAttribute("aria-current");
  });
  it("여러 발화를 지나는 A/B 반복도 현재 발화를 추적하고 돌아온 시각을 강조한다", async () => {
    open();
    custom("1.5", "7.5");
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(1.5));
    expect(screen.getByRole("button", { name: /첫째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    act(() => {
      current = 6.5;
      fireEvent.timeUpdate(element());
    });
    expect(screen.getByRole("button", { name: /둘째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    act(() => {
      current = 7.6;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(1.5);
    expect(screen.getByRole("button", { name: /첫째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
  });
  it("자동 스크롤은 목록에만 적용하고 반복 갱신·수동 읽기·검토 초안과 충돌하지 않는다", async () => {
    open();
    const list = screen.getByRole("region", { name: "전사문 목록" });
    const first = screen.getByRole("button", { name: /첫째 발화/ }),
      second = screen.getByRole("button", { name: /둘째 발화/ });
    const rect = (top: number, height: number) => ({
      top,
      bottom: top + height,
      height,
      left: 0,
      right: 100,
      width: 100,
      x: 0,
      y: top,
      toJSON: () => ({}),
    });
    Object.defineProperties(list, {
      clientHeight: { value: 100 },
      scrollHeight: { value: 1000 },
    });
    const scroll = vi.fn((options: ScrollToOptions) => {
      list.scrollTop = options.top || 0;
    });
    Object.defineProperty(list, "scrollTo", { value: scroll });
    vi.spyOn(list, "getBoundingClientRect").mockImplementation(() =>
      rect(100, 100),
    );
    vi.spyOn(first, "getBoundingClientRect").mockImplementation(() =>
      rect(100 - list.scrollTop, 50),
    );
    vi.spyOn(second, "getBoundingClientRect").mockImplementation(() =>
      rect(600 - list.scrollTop, 50),
    );
    const pageScroll = vi
      .spyOn(window, "scrollTo")
      .mockImplementation(() => {});
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    const draft = screen.getByRole("textbox", { name: "전사문" });
    fireEvent.change(draft, { target: { value: "검토 초안" } });
    draft.focus();
    act(() => {
      current = 1.5;
      fireEvent.timeUpdate(element());
    });
    expect(scroll).not.toHaveBeenCalled();
    act(() => {
      current = 6.5;
      fireEvent.timeUpdate(element());
    });
    expect(scroll).toHaveBeenCalledExactlyOnceWith({
      top: 475,
      behavior: "auto",
    });
    act(() => {
      current = 6.7;
      fireEvent.timeUpdate(element());
    });
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(draft).toHaveValue("검토 초안");
    expect(document.activeElement).toBe(draft);
    expect(pageScroll).not.toHaveBeenCalled();
    fireEvent.wheel(list, { deltaY: -20 });
    expect(
      screen.getByRole("button", { name: "재생 따라가기" }),
    ).toHaveAttribute("aria-pressed", "false");
    act(() => {
      current = 1.5;
      fireEvent.timeUpdate(element());
    });
    expect(first).toHaveAttribute("aria-current", "true");
    expect(scroll).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "재생 따라가기" }));
    expect(scroll).toHaveBeenLastCalledWith({ top: 0, behavior: "auto" });
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
    expect(api.waveform).toHaveBeenCalledTimes(1);
  });
  it("필터에 가려진 현재 발화는 필터를 유지하고 명시적으로 전체 보기로 복귀한다", async () => {
    open(true, {
      ...transcript,
      segments: transcript.segments.map((s, i) =>
        i === 0 ? { ...s, status: "REVIEWED" } : s,
      ),
    });
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    act(() => {
      current = 1.5;
      fireEvent.timeUpdate(element());
    });
    fireEvent.click(screen.getByRole("button", { name: "미확인" }));
    expect(
      screen.queryByRole("button", { name: /첫째 발화/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("현재 발화가 필터에 가려져 있습니다."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "전체에서 보기" }));
    expect(screen.getByRole("button", { name: /첫째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
  });
  it("터치·목록 키보드·스크롤바 조작은 따라가기를 멈추고 버튼으로 다시 켠다", () => {
    open();
    const list = screen.getByRole("region", { name: "전사문 목록" }),
      follow = screen.getByRole("button", { name: "재생 따라가기" });
    for (const action of [
      () => fireEvent.touchMove(list),
      () => fireEvent.keyDown(list, { key: "PageDown" }),
      () => fireEvent.pointerDown(list),
    ]) {
      action();
      expect(follow).toHaveAttribute("aria-pressed", "false");
      fireEvent.click(follow);
      expect(follow).toHaveAttribute("aria-pressed", "true");
    }
    expect(api.originalAudio).not.toHaveBeenCalled();
  });
  it("드래그 구간이 시간 입력·반복 재생과 연결되고 경계를 잡으면 기존 반복을 멈춘다", async () => {
    restorePointer = pointerFixture();
    open(false);
    const input = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    const track = () => document.querySelector(".waveform-track")!;
    fireEvent.pointerDown(input, { pointerId: 1, button: 0, clientX: 200 });
    fireEvent.pointerMove(track(), { pointerId: 1, clientX: 350 });
    expect(screen.getByRole("slider", { name: "A 경계" })).toHaveAttribute(
      "aria-valuenow",
      "2",
    );
    fireEvent.pointerUp(track(), { pointerId: 1, clientX: 350 });
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      2,
    );
    expect(screen.getByRole("spinbutton", { name: "B 끝(초)" })).toHaveValue(5);
    expect(api.originalAudio).not.toHaveBeenCalled();
    expect(play).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(2));
    act(() => {
      current = 5.1;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(2);
    fireEvent.pointerDown(screen.getByRole("slider", { name: "A 경계" }), {
      pointerId: 2,
      button: 0,
      clientX: 200,
    });
    expect(paused).toBe(true);
    fireEvent.pointerMove(track(), { pointerId: 2, clientX: 250 });
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      2,
    );
    fireEvent.pointerUp(track(), { pointerId: 2, clientX: 250 });
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      3,
    );
    expect(screen.getByRole("button", { name: "A/B 반복" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(3));
    act(() => {
      current = 5.1;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(3);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
    expect(api.waveform).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("textbox", { name: "전사문" })).toBeDisabled();
  });
  it("로딩 중 경계를 잡았다 취소하면 이전 A/B가 보존되고 완료 후 재생하지 않는다", async () => {
    restorePointer = pointerFixture();
    let resolve!: (response: string) => void;
    vi.mocked(api.originalAudio).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    open();
    custom("2", "5");
    await screen.findByRole("slider", { name: "A 경계" });
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    const track = document.querySelector(".waveform-track")!;
    fireEvent.pointerDown(screen.getByRole("slider", { name: "A 경계" }), {
      pointerId: 1,
      button: 0,
      clientX: 200,
    });
    fireEvent.pointerMove(track, { pointerId: 1, clientX: 250 });
    fireEvent.pointerCancel(track, { pointerId: 1 });
    await act(async () => resolve(response()));
    expect(play).not.toHaveBeenCalled();
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      2,
    );
    expect(screen.getByRole("spinbutton", { name: "B 끝(초)" })).toHaveValue(5);
    expect(screen.getByRole("button", { name: "A/B 반복" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });
  function custom(a = "1.25", b = "1.85") {
    fireEvent.change(screen.getByRole("spinbutton", { name: "A 시작(초)" }), {
      target: { value: a },
    });
    fireEvent.change(screen.getByRole("spinbutton", { name: "B 끝(초)" }), {
      target: { value: b },
    });
  }
  it("입력한 A/B 범위를 반복하며 끄면 현재 B에서 정지한다", async () => {
    open();
    custom();
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(1.25));
    for (let i = 0; i < 3; i++) {
      act(() => {
        current = 1.9;
        fireEvent.timeUpdate(element());
      });
      expect(current).toBe(1.25);
      expect(paused).toBe(false);
    }
    expect(screen.getByText("A/B 반복 중")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /첫째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복 끄기" }));
    act(() => {
      current = 1.9;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(1.85);
    expect(paused).toBe(true);
  });
  it("현재 위치 A/B 지정은 화면에 반올림한 값 대신 실제 재생 시각을 사용한다", async () => {
    open();
    await clickRow("첫째 발화");
    act(() => {
      current = 1.253;
      fireEvent.timeUpdate(element());
    });
    fireEvent.click(screen.getByRole("button", { name: "현재 위치를 A로" }));
    act(() => {
      current = 1.876;
      fireEvent.timeUpdate(element());
    });
    fireEvent.click(screen.getByRole("button", { name: "현재 위치를 B로" }));
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      1.253,
    );
    expect(screen.getByRole("spinbutton", { name: "B 끝(초)" })).toHaveValue(
      1.876,
    );
  });
  it("잘못된 A/B는 시작할 수 없고 시간 없는 발화에서도 직접 범위를 지정할 수 있다", async () => {
    open();
    custom("3", "2");
    expect(screen.getByRole("button", { name: "A/B 반복" })).toBeDisabled();
    expect(screen.getByText(/간격은 0.1초/)).toBeInTheDocument();
    expect(api.originalAudio).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /시간 없는 발화/ }));
    custom("0", "0.1");
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    expect(current).toBe(0);
    expect(screen.getByText("A/B 반복 중")).toBeInTheDocument();
  });
  it("반복 중 A/B 수정과 지우기는 이전 구간을 멈추고 전사문을 바꾸지 않는다", async () => {
    open();
    custom();
    expect(screen.getByRole("textbox", { name: "전사문" })).toHaveValue(
      "첫째 발화",
    );
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(paused).toBe(false));
    custom("2", "3");
    expect(paused).toBe(true);
    expect(screen.getByRole("button", { name: "A/B 반복" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    fireEvent.click(screen.getByRole("button", { name: "A/B 지우기" }));
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      null,
    );
    expect(screen.getByRole("button", { name: "A/B 반복" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "전사문" })).toHaveValue(
      "첫째 발화",
    );
  });
  it("선택 발화를 A/B로 가져오고 행 선택·탐색·정지는 A/B 반복을 해제한다", async () => {
    open();
    fireEvent.click(screen.getByRole("button", { name: "선택 발화 사용" }));
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      1,
    );
    expect(screen.getByRole("spinbutton", { name: "B 끝(초)" })).toHaveValue(2);
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(paused).toBe(false));
    await clickRow("둘째 발화");
    await waitFor(() => expect(current).toBe(6));
    expect(screen.getByRole("button", { name: "A/B 반복" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    act(() => {
      current = 9.1;
      fireEvent.timeUpdate(element());
    });
    expect(paused).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(1));
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    fireEvent.change(seek, { target: { value: "4" } });
    await waitFor(() => expect(current).toBe(4));
    expect(screen.getByRole("button", { name: "A/B 반복" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    expect(current).toBe(0);
  });
  it("로딩 중 A/B를 지우면 완료 후에도 이전 범위를 재생하지 않는다", async () => {
    let resolve!: (value: string) => void;
    vi.mocked(api.originalAudio).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    open();
    custom();
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    fireEvent.click(screen.getByRole("button", { name: "A/B 지우기" }));
    await act(async () => {
      resolve(response());
    });
    expect(play).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "A/B 반복" })).toBeDisabled();
  });
  it("파일 끝 A/B도 반복하고 닫았다 다시 열면 A/B 설정이 남지 않는다", async () => {
    const view = open();
    custom("9.5", "10");
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(9.5));
    act(() => {
      paused = true;
      current = 10;
      fireEvent.ended(element());
    });
    expect(current).toBe(9.5);
    expect(paused).toBe(false);
    view.unmount();
    open();
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      null,
    );
    expect(screen.getByRole("button", { name: "A/B 반복" })).toBeDisabled();
  });
  it("확대와 이동은 추가 요청이나 재생 없이 원본 시각을 유지한다", async () => {
    open(false);
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    expect(screen.getByLabelText("파형 배율")).toHaveTextContent("4×");
    fireEvent.change(
      screen.getByRole("slider", { name: "파형 표시 구간 이동" }),
      { target: { value: "7.5" } },
    );
    expect(seek).toHaveAttribute("min", "7.5");
    expect(seek).toHaveAttribute("max", "10");
    expect(api.originalAudio).not.toHaveBeenCalled();
    expect(api.waveform).toHaveBeenCalledTimes(1);
    fireEvent.change(seek, { target: { value: "9" } });
    await waitFor(() => expect(current).toBe(9));
    expect(paused).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "전체 보기" }));
    expect(seek).toHaveAttribute("min", "0");
    expect(seek).toHaveAttribute("max", "10");
    expect(current).toBe(9);
  });
  it("A/B 반복 중 확대·축소와 표시 구간 이동은 반복 범위를 바꾸지 않는다", async () => {
    open();
    custom("6.5", "8");
    await screen.findByRole("slider", { name: "파형에서 재생 위치 이동" });
    fireEvent.click(screen.getByRole("button", { name: "A/B 반복" }));
    await waitFor(() => expect(current).toBe(6.5));
    for (let i = 0; i < 4; i++)
      fireEvent.click(screen.getByRole("button", { name: "파형 확대" }));
    expect(screen.getByLabelText("파형 배율")).toHaveTextContent("16×");
    expect(screen.getByRole("button", { name: "파형 확대" })).toBeDisabled();
    fireEvent.change(
      screen.getByRole("slider", { name: "파형 표시 구간 이동" }),
      { target: { value: "0" } },
    );
    expect(current).toBe(6.5);
    expect(paused).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "재생 위치 보기" }));
    fireEvent.click(screen.getByRole("button", { name: "파형 축소" }));
    act(() => {
      current = 8.1;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(6.5);
    expect(screen.getByText("A/B 반복 중")).toBeInTheDocument();
    expect(api.waveform).toHaveBeenCalledTimes(1);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(current).toBe(0));
    expect(screen.getByRole("button", { name: "A/B 반복" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByRole("spinbutton", { name: "A 시작(초)" })).toHaveValue(
      6.5,
    );
  });
  it("선택 구간을 여러 번 반복하고 끄면 이번 구간 끝에서 정지한다", async () => {
    open();
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    for (let i = 0; i < 3; i++) {
      act(() => {
        current = 2.1;
        fireEvent.timeUpdate(element());
      });
      expect(current).toBe(1);
      expect(paused).toBe(false);
    }
    expect(screen.getByText("구간 반복 중")).toBeInTheDocument();
    await clickRow("둘째 발화");
    expect(screen.getByRole("button", { name: /둘째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    expect(
      screen.getByRole("button", { name: /첫째 발화/ }),
    ).not.toHaveAttribute("aria-current");
    act(() => {
      current = 9;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(6);
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    act(() => {
      current = 9;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(9);
    expect(paused).toBe(true);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("파일 끝에 닿은 구간도 반복하고 전체 재생·정지·잘못된 구간은 반복을 해제한다", async () => {
    open();
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    act(() => {
      paused = true;
      current = 10;
      fireEvent.ended(element());
    });
    expect(current).toBe(1);
    expect(paused).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    expect(
      screen.getByRole("checkbox", { name: "구간 반복" }),
    ).not.toBeChecked();
    await waitFor(() => expect(current).toBe(0));
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    await waitFor(() => expect(current).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    expect(
      screen.getByRole("checkbox", { name: "구간 반복" }),
    ).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: /시간 없는 발화/ }));
    expect(screen.getByRole("checkbox", { name: "구간 반복" })).toBeDisabled();
  });
  it("파형 이동은 재생/일시정지 상태를 유지하고 반복 제한을 해제한다", async () => {
    open();
    const seek = await screen.findByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    expect(api.originalAudio).not.toHaveBeenCalled();
    fireEvent.change(seek, { target: { value: "4" } });
    await waitFor(() => expect(current).toBe(4));
    expect(paused).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    await waitFor(() => expect(paused).toBe(false));
    fireEvent.change(seek, { target: { value: "7" } });
    await waitFor(() => expect(current).toBe(7));
    expect(
      screen.getByRole("checkbox", { name: "구간 반복" }),
    ).not.toBeChecked();
    expect(paused).toBe(false);
    expect(screen.getByText("원본 재생 중")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /첫째 발화/ }),
    ).not.toHaveAttribute("aria-current");
    act(() => {
      current = 9.1;
      fireEvent.timeUpdate(element());
    });
    expect(paused).toBe(false);
  });
  it("파형 실패는 음성 재생을 막지 않으며 파형만 다시 요청한다", async () => {
    vi.mocked(api.waveform).mockRejectedValueOnce(new Error("파형 오류"));
    open();
    expect(await screen.findByText("파형 오류")).toBeInTheDocument();
    await clickRow("첫째 발화");
    fireEvent.click(screen.getByRole("button", { name: "파형 다시 불러오기" }));
    expect(
      await screen.findByRole("slider", { name: "파형에서 재생 위치 이동" }),
    ).toBeInTheDocument();
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("기본 플레이어로 선택 구간 밖을 탐색하면 반복을 해제한다", async () => {
    open();
    fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
    await waitFor(() => expect(play).toHaveBeenCalled());
    act(() => {
      current = 5;
      fireEvent.seeking(element());
    });
    expect(
      screen.getByRole("checkbox", { name: "구간 반복" }),
    ).not.toBeChecked();
    act(() => {
      current = 6;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(6);
    expect(paused).toBe(false);
  });
  it("다른 원본의 파형은 표시하지 않고 닫으면 파형 요청을 취소한다", async () => {
    vi.mocked(api.waveform).mockResolvedValueOnce({
      version: 1,
      source_sha256: "wrong",
      duration_seconds: 10,
      peaks: [1],
    });
    const view = open();
    expect(
      await screen.findByText("파형 정보를 확인할 수 없습니다."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    const signal = vi.mocked(api.waveform).mock.calls[0][1];
    view.unmount();
    expect(signal.aborted).toBe(true);
  });
  it("처음에는 음성을 받지 않고 발화 클릭 시 시작부터 끝까지만 재생한다", async () => {
    open();
    expect(api.originalAudio).not.toHaveBeenCalled();
    await clickRow("첫째 발화");
    expect(current).toBe(1);
    expect(paused).toBe(false);
    expect(element().getAttribute("src")).toBe("/__private_audio/p1/j1");
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /첫째 발화/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    act(() => {
      current = 2.1;
      fireEvent.timeUpdate(element());
    });
    expect(current).toBe(2);
    expect(paused).toBe(true);
    expect(screen.getByText("구간 재생 완료")).toBeInTheDocument();
    await clickRow("둘째 발화");
    expect(current).toBe(6);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("음성을 받는 중 다른 발화를 누르면 마지막 선택만 재생한다", async () => {
    let resolve!: (value: string) => void;
    vi.mocked(api.originalAudio).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    open();
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    fireEvent.click(screen.getByRole("button", { name: /둘째 발화/ }));
    await act(async () => {
      resolve(response());
    });
    await waitFor(() => expect(play).toHaveBeenCalledTimes(1));
    expect(current).toBe(6);
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("원본 재생은 이전 구간의 끝에서 멈추지 않고 정지는 재생을 끝낸다", async () => {
    open();
    await clickRow("첫째 발화");
    fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
    await waitFor(() => expect(current).toBe(0));
    act(() => {
      current = 4;
      fireEvent.timeUpdate(element());
    });
    expect(paused).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "정지" }));
    expect(paused).toBe(true);
    expect(current).toBe(0);
    expect(screen.getByText("정지됨")).toBeInTheDocument();
  });
  it("시간 없는 발화는 편집 선택만 하고 음성을 임의 재생하지 않는다", () => {
    open();
    fireEvent.click(screen.getByRole("button", { name: /시간 없는 발화/ }));
    expect(api.originalAudio).not.toHaveBeenCalled();
    expect(play).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "시간 정보가 없는 발화",
    );
    expect(screen.getByLabelText("전사문")).toHaveValue("시간 없는 발화");
  });
  it("권한/서버 오류 후에 공개 URL로 우회하지 않고 사용자 재시도만 받는다", async () => {
    vi.mocked(api.originalAudio).mockRejectedValueOnce(
      new Error("관리자 승인 대기 중입니다."),
    );
    open();
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("승인 대기");
    expect(play).not.toHaveBeenCalled();
    await clickRow("첫째 발화");
    expect(api.originalAudio).toHaveBeenCalledTimes(2);
    expect(element().getAttribute("src")).toBe("/__private_audio/p1/j1");
  });
  it("잘못된 원본 해시 메타데이터는 인증된 재생 URL을 요청하지 않는다", async () => {
    open(true, {
      ...transcript,
      source: { ...transcript.source!, source_sha256: "invalid" },
    });
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("SHA-256");
    expect(play).not.toHaveBeenCalled();
    expect(api.originalAudio).not.toHaveBeenCalled();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
  it("닫을 때 재생을 정리하고 URL 준비 중인 요청을 중단한다", async () => {
    const view = open();
    await clickRow("첫째 발화");
    view.unmount();
    expect(paused).toBe(true);
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();
    let resolve!: (value: string) => void;
    vi.mocked(api.originalAudio).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    const next = open();
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    const signal = vi.mocked(api.originalAudio).mock.calls.at(-1)![1];
    next.unmount();
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      resolve(response());
    });
  });
  it("읽기 전용 사용자도 음성을 재생하고 브라우저 재생 거부를 안내받는다", async () => {
    play.mockRejectedValueOnce(new Error("NotAllowedError"));
    open(false);
    fireEvent.click(screen.getByRole("button", { name: /첫째 발화/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "다시 눌러주세요",
    );
    expect(screen.getByLabelText("전사문")).toBeDisabled();
    await clickRow("첫째 발화");
    expect(api.originalAudio).toHaveBeenCalledTimes(1);
  });
  it("미디어 오류 뒤 다시 인증 URL을 요청할 수 있다", async () => {
    open();
    await clickRow("첫째 발화");
    fireEvent.error(element());
    expect(screen.getByRole("alert")).toHaveTextContent("읽을 수 없습니다");
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /둘째 발화/ }));
    await waitFor(() => expect(api.originalAudio).toHaveBeenCalledTimes(2));
  });
});

it("재생 속도 변경은 원본과 A/B 값을 유지하고 새 다운로드를 만들지 않는다", async () => {
  open();
  await screen.findByRole("slider", { name: "파형에서 재생 위치 이동" });
  fireEvent.change(screen.getByLabelText("재생 속도"), {
    target: { value: "1.5" },
  });
  expect(element().playbackRate).toBe(1.5);
  expect(api.originalAudio).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "처음부터 재생" }));
  await waitFor(() => expect(paused).toBe(false));
  expect(element().playbackRate).toBe(1.5);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
});
it("앞뒤 5초 이동은 재생 상태를 유지하며 양끝을 제한하고 반복을 해제한다", async () => {
  open();
  fireEvent.click(screen.getByRole("button", { name: "5초 앞으로" }));
  await waitFor(() => expect(current).toBe(5));
  expect(paused).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "5초 뒤로" }));
  await waitFor(() => expect(current).toBe(0));
  fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
  await waitFor(() => expect(current).toBe(1));
  fireEvent.click(screen.getByRole("button", { name: "5초 앞으로" }));
  await waitFor(() => expect(current).toBe(6));
  expect(paused).toBe(false);
  expect(screen.getByRole("checkbox", { name: "구간 반복" })).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "5초 앞으로" }));
  await waitFor(() => expect(current).toBe(10));
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
});

it("분할·병합 후 이전 구간 재생을 멈추고 새 시각으로 재생하며 원본을 재사용한다", async () => {
  const parent = transcript.segments[0];
  const parts = [
    {
      ...parent,
      id: "child-a",
      text: "첫째",
      start_ms: 1000,
      end_ms: 1500,
      revision: 1,
    },
    {
      ...parent,
      id: "child-b",
      text: " 발화",
      start_ms: 1500,
      end_ms: 2000,
      revision: 1,
    },
  ];
  const divided = {
    ...transcript,
    structure_revision: 1,
    segments: [...parts, ...transcript.segments.slice(1)],
  };
  const merged = { ...parent, id: "merged", revision: 1 };
  vi.mocked(api.splitSegment).mockResolvedValue({
    transcript: divided,
    operation_id: "op1",
    selected_segment_id: "child-a",
  });
  vi.mocked(api.mergeSegments).mockResolvedValue({
    transcript: {
      ...transcript,
      structure_revision: 2,
      segments: [merged, ...transcript.segments.slice(1)],
    },
    operation_id: "op2",
    selected_segment_id: "merged",
  });
  function WorkingEditor() {
    const [data, setData] = useState(transcript);
    return (
      <TranscriptEditor
        transcript={data}
        setTranscript={setData}
        context={context}
        draftScope="media-structure"
        onClose={() => {}}
      />
    );
  }
  render(<WorkingEditor />);
  await clickRow("첫째 발화");
  expect(paused).toBe(false);
  fireEvent.click(screen.getByText("분할·병합"));
  fireEvent.change(screen.getByLabelText("분할 문자 위치"), {
    target: { value: "2" },
  });
  fireEvent.change(screen.getByLabelText("분할 시각(초)"), {
    target: { value: "1.5" },
  });
  fireEvent.click(screen.getByRole("button", { name: "두 발화로 분할" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("첫째"),
  );
  expect(paused).toBe(true);
  expect(current).toBe(0);
  const rows = screen
    .getByRole("region", { name: "전사문 목록" })
    .querySelectorAll("button");
  fireEvent.click(rows[1]);
  await waitFor(() => expect(current).toBe(1.5));
  expect(paused).toBe(false);
  act(() => {
    current = 2.1;
    fireEvent.timeUpdate(element());
  });
  expect(current).toBe(2);
  expect(paused).toBe(true);
  fireEvent.click(rows[0]);
  await waitFor(() => expect(current).toBe(1));
  fireEvent.click(screen.getByText("분할·병합"));
  fireEvent.change(screen.getByLabelText("연결 문자"), {
    target: { value: "" },
  });
  fireEvent.click(screen.getByRole("button", { name: "다음 발화와 병합" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("첫째 발화"),
  );
  expect(paused).toBe(true);
  expect(current).toBe(0);
  await clickRow("첫째 발화");
  expect(current).toBe(1);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
  expect(api.waveform).toHaveBeenCalledTimes(1);
});

it("되돌리기는 이전 반복을 멈추고 복원한 원래 구간을 원본 재다운로드 없이 재생한다", async () => {
  const parent = transcript.segments[0];
  const parts = [
    { ...parent, id: "child-a", text: "첫째", end_ms: 1500 },
    { ...parent, id: "child-b", text: " 발화", start_ms: 1500 },
  ];
  const divided: Transcript = {
    ...transcript,
    structure_revision: 1,
    segments: [...parts, ...transcript.segments.slice(1)],
    structure_undo: {
      event_id: "split-event",
      operation: "SPLIT",
      can_undo: true,
      blocked_reason: "",
      current_segments: parts,
      restored_segments: [parent],
    },
  };
  vi.mocked(api.undoStructure).mockResolvedValue({
    transcript: {
      ...transcript,
      structure_revision: 2,
      structure_undo: null,
      segments: [{ ...parent, revision: 3 }, ...transcript.segments.slice(1)],
    },
    operation_id: "undo-event",
    selected_segment_id: parent.id,
  });
  function WorkingEditor() {
    const [data, setData] = useState(divided);
    return (
      <TranscriptEditor
        transcript={data}
        setTranscript={setData}
        context={context}
        draftScope="undo-media"
        onClose={() => {}}
      />
    );
  }
  render(<WorkingEditor />);
  fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
  await waitFor(() => expect(paused).toBe(false));
  expect(current).toBe(1);
  fireEvent.click(screen.getByText("분할·병합 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "마지막 분할 되돌리기" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("첫째 발화"),
  );
  expect(current).toBe(0);
  expect(paused).toBe(true);
  expect(screen.getByRole("checkbox", { name: "구간 반복" })).not.toBeChecked();
  await clickRow("첫째 발화");
  await waitFor(() => expect(paused).toBe(false));
  expect(current).toBe(1);
  act(() => {
    current = 2.1;
    fireEvent.timeUpdate(element());
  });
  expect(current).toBe(2);
  expect(paused).toBe(true);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
  expect(api.waveform).toHaveBeenCalledTimes(1);
});

it("다시 실행은 반복을 멈추고 분할 시각으로 재생하며 원본과 파형을 재사용한다", async () => {
  const parent = transcript.segments[0];
  const parts = [
    { ...parent, id: "child-a", text: "첫째", end_ms: 1500, revision: 3 },
    { ...parent, id: "child-b", text: " 발화", start_ms: 1500, revision: 3 },
  ];
  const restored: Transcript = {
    ...transcript,
    structure_revision: 2,
    structure_redo: {
      event_id: "undo-event",
      operation: "SPLIT",
      can_redo: true,
      blocked_reason: "",
      current_segments: [parent],
      restored_segments: parts,
    },
  };
  vi.mocked(api.redoStructure).mockResolvedValue({
    transcript: {
      ...transcript,
      structure_revision: 3,
      structure_redo: null,
      segments: [...parts, ...transcript.segments.slice(1)],
    },
    operation_id: "redo-event",
    selected_segment_id: parts[0].id,
  });
  function WorkingEditor() {
    const [data, setData] = useState(restored);
    return (
      <TranscriptEditor
        transcript={data}
        setTranscript={setData}
        context={context}
        draftScope="redo-media"
        onClose={() => {}}
      />
    );
  }
  render(<WorkingEditor />);
  fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
  await waitFor(() => expect(paused).toBe(false));
  fireEvent.click(screen.getByText("분할·병합 다시 실행"));
  fireEvent.click(screen.getByRole("button", { name: "분할 다시 실행" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("첫째"),
  );
  expect(current).toBe(0);
  expect(paused).toBe(true);
  expect(screen.getByRole("checkbox", { name: "구간 반복" })).not.toBeChecked();
  fireEvent.click(
    screen
      .getByRole("region", { name: "전사문 목록" })
      .querySelectorAll("button")[1],
  );
  await waitFor(() => expect(current).toBe(1.5));
  expect(paused).toBe(false);
  act(() => {
    current = 2.1;
    fireEvent.timeUpdate(element());
  });
  expect(current).toBe(2);
  expect(paused).toBe(true);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
  expect(api.waveform).toHaveBeenCalledTimes(1);
});

it("공백 후보는 기존 반복을 끄고 해당 원본 범위만 재생하며 전사 선택은 유지한다", async () => {
  vi.mocked(api.audioCoverage).mockResolvedValue({
    version: 1,
    method: "rms_sound_intervals",
    source_sha256: transcript.source!.source_sha256,
    result_sha256: "source-result",
    threshold_db: -35,
    window_ms: 20,
    minimum_silence_ms: 400,
    minimum_gap_ms: 300,
    duration_ms: 10000,
    structure_revision: 0,
    segment_revisions: { s1: 1, s2: 1, s3: 1 },
    sound_interval_count: 2,
    unknown_time_count: 1,
    empty_text_count: 0,
    candidate_count: 1,
    candidate_duration_ms: 1500,
    candidates: [{ start_ms: 3000, end_ms: 4500 }],
    truncated: false,
  });
  open();
  fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
  await waitFor(() => expect(current).toBe(1));
  fireEvent.click(screen.getByText("음성 공백 확인"));
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "0:03.0–0:04.5 공백 후보 듣기" }),
  );
  await waitFor(() => expect(current).toBe(3));
  expect(screen.getByRole("checkbox", { name: "구간 반복" })).not.toBeChecked();
  expect(screen.getByLabelText("전사문")).toHaveValue("첫째 발화");
  act(() => {
    current = 4.6;
    fireEvent.timeUpdate(element());
  });
  expect(current).toBe(4.5);
  expect(paused).toBe(true);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
  expect(api.waveform).toHaveBeenCalledTimes(1);
});

it("후보 듣기 뒤 추가한 발화도 원본 재다운로드 없이 해당 시각으로 재생한다", async () => {
  const manual = {
    ...transcript.segments[0],
    id: "manual",
    text: "빠진 발화",
    original_text: "",
    candidates: [],
    start_ms: 3000,
    end_ms: 4500,
    agreement: "HUMAN_ADDED" as const,
    manually_added: true,
    source_segment_ids: [],
  };
  vi.mocked(api.audioCoverage).mockResolvedValue({
    version: 1,
    method: "rms_sound_intervals",
    source_sha256: transcript.source!.source_sha256,
    result_sha256: "source-result",
    threshold_db: -35,
    window_ms: 20,
    minimum_silence_ms: 400,
    minimum_gap_ms: 300,
    duration_ms: 10000,
    structure_revision: 0,
    segment_revisions: { s1: 1, s2: 1, s3: 1 },
    sound_interval_count: 2,
    unknown_time_count: 1,
    empty_text_count: 0,
    candidate_count: 1,
    candidate_duration_ms: 1500,
    candidates: [{ start_ms: 3000, end_ms: 4500 }],
    truncated: false,
  });
  vi.mocked(api.insertSegment).mockResolvedValue({
    transcript: {
      ...transcript,
      structure_revision: 1,
      segments: [
        transcript.segments[0],
        manual,
        ...transcript.segments.slice(1),
      ],
    },
    selected_segment_id: "manual",
    operation_id: "insert",
  });
  function WorkingEditor() {
    const [data, setData] = useState(transcript);
    return (
      <TranscriptEditor
        transcript={data}
        setTranscript={setData}
        context={context}
        draftScope="insert-media"
        onClose={() => {}}
      />
    );
  }
  render(<WorkingEditor />);
  fireEvent.click(screen.getByText("음성 공백 확인"));
  fireEvent.click(screen.getByRole("button", { name: "공백 후보 분석" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "0:03.0–0:04.5 공백 후보 듣기" }),
  );
  await waitFor(() => expect(current).toBe(3));
  fireEvent.click(
    screen.getByRole("button", { name: "0:03.0–0:04.5 발화 추가" }),
  );
  fireEvent.change(screen.getByLabelText("추가 발화"), {
    target: { value: "빠진 발화" },
  });
  fireEvent.click(screen.getByRole("button", { name: "발화 추가 저장" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("빠진 발화"),
  );
  expect(paused).toBe(true);
  expect(current).toBe(0);
  await clickRow("빠진 발화");
  await waitFor(() => expect(current).toBe(3));
  act(() => {
    current = 4.6;
    fireEvent.timeUpdate(element());
  });
  expect(current).toBe(4.5);
  expect(paused).toBe(true);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
  expect(api.waveform).toHaveBeenCalledTimes(1);
});

it("재생 중인 직접 추가 발화를 삭제하면 반복을 멈추고 복원 후 같은 원본 구간을 재생한다", async () => {
  const manual = {
    ...transcript.segments[0],
    id: "manual",
    text: "삭제 검증",
    original_text: "",
    candidates: [],
    source_segment_ids: [],
    manually_added: true,
    agreement: "HUMAN_ADDED" as const,
    start_ms: 3000,
    end_ms: 4500,
  };
  const initial = {
    ...transcript,
    structure_revision: 1,
    segments: [manual, ...transcript.segments],
  };
  vi.mocked(api.deleteSegment).mockResolvedValue({
    operation_id: "delete",
    selected_segment_id: "s1",
    transcript: {
      ...transcript,
      structure_revision: 2,
      structure_undo: {
        event_id: "delete",
        operation: "DELETE",
        can_undo: true,
        blocked_reason: "",
        current_segments: [],
        restored_segments: [manual],
      },
    },
  });
  vi.mocked(api.undoStructure).mockResolvedValue({
    operation_id: "undo",
    selected_segment_id: "manual",
    transcript: {
      ...initial,
      structure_revision: 3,
      segments: [{ ...manual, revision: 3 }, ...transcript.segments],
    },
  });
  function WorkingEditor() {
    const [data, setData] = useState<Transcript>(initial);
    return (
      <TranscriptEditor
        transcript={data}
        setTranscript={setData}
        context={context}
        draftScope="delete-media"
        onClose={() => {}}
      />
    );
  }
  render(<WorkingEditor />);
  await clickRow("삭제 검증");
  await waitFor(() => expect(current).toBe(3));
  fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
  fireEvent.click(screen.getByText("직접 추가 발화 삭제"));
  fireEvent.click(screen.getByRole("button", { name: "이 발화 삭제" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("첫째 발화"),
  );
  expect(paused).toBe(true);
  expect(current).toBe(0);
  expect(screen.getByRole("checkbox", { name: "구간 반복" })).not.toBeChecked();
  fireEvent.click(screen.getByText("발화 삭제 되돌리기"));
  fireEvent.click(screen.getByRole("button", { name: "삭제한 발화 복원" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue("삭제 검증"),
  );
  await clickRow("삭제 검증");
  await waitFor(() => expect(current).toBe(3));
  act(() => {
    current = 4.7;
    fireEvent.timeUpdate(element());
  });
  expect(current).toBe(4.5);
  expect(paused).toBe(true);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
  expect(api.waveform).toHaveBeenCalledTimes(1);
});

it("삭제 목록에서 듣고 선택 복원한 발화도 원본 재다운로드 없이 저장 시각으로 재생한다", async () => {
  const manual = {
    ...transcript.segments[0],
    id: "deleted",
    text: "선택 복원 검증",
    original_text: "",
    candidates: [],
    source_segment_ids: [],
    manually_added: true,
    agreement: "HUMAN_ADDED" as const,
    revision: 2,
    start_ms: 3000,
    end_ms: 4500,
  };
  vi.mocked(api.deletedSegments).mockResolvedValue({
    structure_revision: 0,
    segment_revisions: { s1: 1, s2: 1, s3: 1 },
    source_sha256: transcript.source!.source_sha256,
    result_sha256: transcript.source!.result_sha256,
    items: [
      {
        segment: manual,
        deletion_event_id: "delete",
        deleted_at: "2026-11-30T00:00:00Z",
        deleted_by: "검증자",
        can_restore: true,
        blocked_reason: "",
      },
    ],
  });
  vi.mocked(api.restoreSegment).mockResolvedValue({
    operation_id: "restore",
    selected_segment_id: manual.id,
    transcript: {
      ...transcript,
      structure_revision: 1,
      segments: [
        transcript.segments[0],
        { ...manual, revision: 3 },
        ...transcript.segments.slice(1),
      ],
    },
  });
  function WorkingEditor() {
    const [data, setData] = useState(transcript);
    return (
      <TranscriptEditor
        transcript={data}
        setTranscript={setData}
        context={context}
        draftScope="selected-restore-media"
        onClose={() => {}}
      />
    );
  }
  render(<WorkingEditor />);
  await clickRow("첫째 발화");
  fireEvent.click(screen.getByRole("checkbox", { name: "구간 반복" }));
  fireEvent.click(screen.getByText("삭제한 발화"));
  fireEvent.click(screen.getByRole("button", { name: "삭제 목록 불러오기" }));
  fireEvent.click(
    await screen.findByRole("button", { name: /0:03.0–0:04.5 선택 복원 검증/ }),
  );
  fireEvent.click(screen.getByRole("button", { name: "삭제 발화 구간 듣기" }));
  await waitFor(() => expect(current).toBe(3));
  expect(screen.getByRole("checkbox", { name: "구간 반복" })).not.toBeChecked();
  expect(screen.getByLabelText("전사문")).toHaveValue("첫째 발화");
  fireEvent.click(screen.getByRole("button", { name: "선택 발화 복원" }));
  await waitFor(() =>
    expect(screen.getByLabelText("전사문")).toHaveValue(manual.text),
  );
  expect(paused).toBe(true);
  expect(current).toBe(0);
  await clickRow("선택 복원 검증");
  await waitFor(() => expect(current).toBe(3));
  act(() => {
    current = 4.6;
    fireEvent.timeUpdate(element());
  });
  expect(current).toBe(4.5);
  expect(paused).toBe(true);
  expect(api.originalAudio).toHaveBeenCalledTimes(1);
  expect(api.waveform).toHaveBeenCalledTimes(1);
});
