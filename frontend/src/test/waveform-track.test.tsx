import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WaveformTrack from "../components/WaveformTrack";
import type { TimeRange } from "../services/audio-timeline";
import { pointerFixture } from "./pointer-fixture";

let restore: () => void;
const seek = vi.fn(),
  edit = vi.fn(),
  change = vi.fn();
const full = { start: 0, end: 10, width: 10 };
function Harness({
  view = full,
  initial = { start: 2, end: 6 },
  limit = 10,
}: {
  view?: typeof full;
  initial?: TimeRange | null;
  limit?: number;
}) {
  const [range, setRange] = useState<TimeRange | null>(initial);
  return (
    <>
      <WaveformTrack
        duration={10}
        limit={limit}
        view={view}
        position={0}
        selection={null}
        abSelection={range}
        path=""
        onSeek={seek}
        onABEditStart={edit}
        onABChange={(range) => {
          change(range);
          setRange(range);
        }}
      />
      <output aria-label="구간 값">
        {range ? `${range.start}/${range.end}` : "없음"}
      </output>
    </>
  );
}
function track() {
  return document.querySelector(".waveform-track")!;
}
function start(target: Element, x: number, extra: PointerEventInit = {}) {
  fireEvent.pointerDown(target, {
    pointerId: 1,
    button: 0,
    clientX: x,
    ...extra,
  });
}
function move(x: number, extra: PointerEventInit = {}) {
  fireEvent.pointerMove(track(), { pointerId: 1, clientX: x, ...extra });
}
function finish(x: number) {
  fireEvent.pointerUp(track(), { pointerId: 1, clientX: x });
}
beforeEach(() => {
  vi.resetAllMocks();
  restore = pointerFixture();
});
afterEach(() => {
  cleanup();
  restore();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("파형 포인터 선택과 경계", () => {
  it("손잡이를 클릭하면 값이 유지되고 잡은 위치가 달라도 이동량만 반영한다", () => {
    render(<Harness />);
    const a = screen.getByRole("slider", { name: "A 경계" });
    start(a, 210);
    finish(210);
    expect(change).not.toHaveBeenCalled();
    start(a, 210);
    move(260);
    finish(260);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("3/6");
    const b = screen.getByRole("slider", { name: "B 경계" });
    start(b, 390);
    move(440);
    finish(440);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("3/7");
  });
  it("외부 시간 입력과 지우기 후에는 오래된 선택 안내를 남기지 않는다", () => {
    const props = {
      duration: 10,
      limit: 10,
      view: full,
      position: 0,
      selection: null,
      path: "",
      onSeek: seek,
      onABEditStart: edit,
      onABChange: change,
    };
    const view = render(
      <WaveformTrack {...props} abSelection={{ start: 2, end: 6 }} />,
    );
    expect(
      screen.getByText("A 2.000초 · B 6.000초 지정됨"),
    ).toBeInTheDocument();
    view.rerender(
      <WaveformTrack {...props} abSelection={{ start: 3, end: 5 }} />,
    );
    expect(
      screen.getByText("A 3.000초 · B 5.000초 지정됨"),
    ).toBeInTheDocument();
    view.rerender(<WaveformTrack {...props} abSelection={null} />);
    expect(screen.getByText(/클릭해 이동/)).toBeInTheDocument();
    expect(
      screen.queryByRole("slider", { name: "A 경계" }),
    ).not.toBeInTheDocument();
  });
  it.each(["mouse", "touch", "pen"])(
    "%s 드래그는 미리보기 후 놓을 때만 A/B를 반영한다",
    (pointerType) => {
      render(<Harness initial={null} />);
      start(
        screen.getByRole("slider", { name: "파형에서 재생 위치 이동" }),
        200,
        { pointerType },
      );
      move(400, { pointerType });
      expect(screen.getByLabelText("구간 값")).toHaveTextContent("없음");
      expect(screen.getByRole("slider", { name: "A 경계" })).toHaveAttribute(
        "aria-valuenow",
        "2",
      );
      finish(400);
      expect(screen.getByLabelText("구간 값")).toHaveTextContent("2/6");
      expect(change).toHaveBeenCalledTimes(1);
      expect(seek).not.toHaveBeenCalled();
    },
  );
  it("역방향 드래그도 시작과 끝을 정렬하고 단일 클릭은 위치 이동만 한다", () => {
    render(<Harness initial={null} />);
    const input = screen.getByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    start(input, 450);
    move(250);
    finish(250);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("3/7");
    start(input, 300);
    finish(300);
    expect(seek).toHaveBeenCalledExactlyOnceWith(4);
    expect(change).toHaveBeenCalledTimes(1);
  });
  it("A/B 경계는 서로 교차하지 않고 원본 끝 밖으로 나가지 않는다", () => {
    render(<Harness />);
    start(screen.getByRole("slider", { name: "A 경계" }), 200);
    move(500);
    finish(500);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("5.9/6");
    start(screen.getByRole("slider", { name: "B 경계" }), 400);
    move(150);
    finish(150);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("5.9/6");
    start(screen.getByRole("slider", { name: "B 경계" }), 400);
    move(900);
    finish(900);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("5.9/10");
    start(screen.getByRole("slider", { name: "A 경계" }), 395);
    move(-100);
    finish(-100);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("0/10");
  });
  it.each(["Escape", "pointercancel", "lostpointercapture"])(
    "%s는 원래 범위를 보존하고 캡처를 해제한다",
    (event) => {
      render(<Harness />);
      const input = screen.getByRole("slider", {
        name: "파형에서 재생 위치 이동",
      });
      start(input, 250);
      move(500);
      if (event === "Escape") fireEvent.keyDown(input, { key: "Escape" });
      else if (event === "pointercancel")
        fireEvent.pointerCancel(track(), { pointerId: 1 });
      else fireEvent.lostPointerCapture(track(), { pointerId: 1 });
      finish(500);
      expect(screen.getByLabelText("구간 값")).toHaveTextContent("2/6");
      expect(change).not.toHaveBeenCalled();
      expect(seek).not.toHaveBeenCalled();
      expect((track() as HTMLElement).hasPointerCapture(1)).toBe(false);
    },
  );
  it("확대·이동된 표시 범위에서도 원본 시각으로 지정하고 키보드로 조절한다", () => {
    render(<Harness view={{ start: 6, end: 8, width: 2 }} initial={null} />);
    start(screen.getByRole("slider", { name: "파형에서 재생 위치 이동" }), 200);
    move(400);
    finish(400);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("6.4/7.2");
    fireEvent.keyDown(screen.getByRole("slider", { name: "A 경계" }), {
      key: "ArrowRight",
    });
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("6.41/7.2");
    fireEvent.keyDown(screen.getByRole("slider", { name: "B 경계" }), {
      key: "ArrowLeft",
      shiftKey: true,
    });
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("6.41/7.1");
    expect(seek).not.toHaveBeenCalled();
  });
  it("최소 간격 미만 드래그는 기존 범위를 바꾸지 않는다", () => {
    render(<Harness view={{ start: 0, end: 2, width: 2 }} />);
    start(screen.getByRole("slider", { name: "파형에서 재생 위치 이동" }), 200);
    move(210);
    finish(210);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("2/6");
    expect(screen.getByText("0.1초 이상 드래그하세요.")).toBeInTheDocument();
    expect(change).not.toHaveBeenCalled();
    expect(seek).not.toHaveBeenCalled();
  });
  it("다른 포인터와 보조 버튼은 진행 중인 선택을 바꾸지 않는다", () => {
    render(<Harness initial={null} />);
    const input = screen.getByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    start(input, 200, { button: 2 });
    finish(400);
    expect(change).not.toHaveBeenCalled();
    start(input, 200);
    move(400, { pointerId: 2 });
    fireEvent.pointerCancel(track(), { pointerId: 2 });
    finish(400);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("2/6");
  });
  it("실제 디코딩 길이를 넘지 않고 화면이 바뀌거나 닫히면 드래그를 취소한다", () => {
    const view = render(<Harness initial={null} limit={9} />);
    const input = screen.getByRole("slider", {
      name: "파형에서 재생 위치 이동",
    });
    start(input, 100);
    move(600);
    finish(600);
    expect(screen.getByLabelText("구간 값")).toHaveTextContent("0/9");
    change.mockClear();
    start(input, 200);
    move(400);
    view.rerender(
      <Harness
        initial={null}
        limit={9}
        view={{ start: 5, end: 10, width: 5 }}
      />,
    );
    finish(400);
    expect(change).not.toHaveBeenCalled();
    start(input, 200);
    move(400);
    view.unmount();
    expect(change).not.toHaveBeenCalled();
    expect(HTMLElement.prototype.releasePointerCapture).toHaveBeenCalled();
  });
});
