import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import {
  draggedRange,
  pointerSeconds,
  MIN_AB_SECONDS,
  type ABDragKind,
  type TimeRange,
} from "../services/audio-timeline";

type Gesture = {
  id: number;
  kind: ABDragKind;
  x: number;
  anchor: number;
  left: number;
  pixels: number;
  view: TimeRange;
  base: TimeRange | null;
  moved: boolean;
  editing: boolean;
};

export default function WaveformTrack({
  duration,
  limit,
  view,
  position,
  selection,
  abSelection,
  path,
  onSeek,
  onABChange,
  onABEditStart,
  onGestureChange,
}: {
  duration: number;
  limit: number;
  view: TimeRange & { width: number };
  position: number;
  selection: TimeRange | null;
  abSelection: TimeRange | null;
  path: string;
  onSeek: (seconds: number) => void;
  onABChange: (range: TimeRange) => void;
  onABEditStart: () => void;
  onGestureChange?: (active: boolean) => void;
}) {
  const track = useRef<HTMLDivElement>(null);
  const gesture = useRef<Gesture | null>(null);
  const [preview, setPreview] = useState<TimeRange | null>(null);
  const [notice, setNotice] = useState("");
  const shown = preview || abSelection;
  const seekPosition = Math.max(view.start, Math.min(view.end, position));
  function release() {
    const current = gesture.current;
    gesture.current = null;
    if (current) onGestureChange?.(false);
    if (current && track.current?.hasPointerCapture?.(current.id))
      track.current.releasePointerCapture(current.id);
  }
  function cancel() {
    if (!gesture.current) return;
    release();
    setPreview(null);
    setNotice("구간 조절 취소됨");
  }
  useEffect(() => {
    const blur = () => cancel();
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("blur", blur);
      release();
    };
  }, []);
  useLayoutEffect(() => {
    cancel();
  }, [view.start, view.end, limit]);
  useLayoutEffect(() => {
    cancel();
    setNotice("");
  }, [abSelection?.start, abSelection?.end]);

  function begin(kind: ABDragKind, event: PointerEvent<HTMLElement>) {
    if (event.button !== 0 || event.isPrimary === false || gesture.current)
      return;
    const box = track.current?.getBoundingClientRect();
    if (!box) return;
    const at = pointerSeconds(event.clientX, box.left, box.width, view);
    if (at === null || (kind !== "new" && !abSelection)) return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.focus({ preventScroll: true });
    try {
      track.current?.setPointerCapture(event.pointerId);
    } catch {
      setNotice("드래그를 시작하지 못했습니다. 다시 시도하세요.");
      return;
    }
    gesture.current = {
      id: event.pointerId,
      kind,
      x: event.clientX,
      anchor: at,
      left: box.left,
      pixels: box.width,
      view: { start: view.start, end: view.end },
      base: abSelection,
      moved: false,
      editing: kind !== "new",
    };
    onGestureChange?.(true);
    setNotice("");
    if (kind !== "new") {
      setPreview(abSelection);
      onABEditStart();
    }
  }
  function update(event: PointerEvent<HTMLElement>) {
    const current = gesture.current;
    if (!current || current.id !== event.pointerId) return null;
    const at = pointerSeconds(
      event.clientX,
      current.left,
      current.pixels,
      current.view,
    );
    if (at === null) return null;
    if (
      Math.abs(event.clientX - current.x) >= (current.kind === "new" ? 4 : 0.5)
    )
      current.moved = true;
    if (!current.moved) return null;
    if (!current.editing) {
      current.editing = true;
      onABEditStart();
    }
    const range = draggedRange(
      current.kind,
      current.anchor,
      current.kind === "new"
        ? at
        : (current.kind === "A" ? current.base!.start : current.base!.end) +
            at -
            current.anchor,
      current.base,
      limit,
    );
    setPreview(range);
    if (range)
      setNotice(`A ${range.start.toFixed(3)}초 · B ${range.end.toFixed(3)}초`);
    return range;
  }
  function finish(event: PointerEvent<HTMLElement>) {
    const current = gesture.current;
    if (!current || current.id !== event.pointerId) return;
    const range = update(event);
    release();
    setPreview(null);
    if (current.kind === "new" && !current.moved) {
      const at = pointerSeconds(
        event.clientX,
        current.left,
        current.pixels,
        current.view,
      );
      if (at !== null) onSeek(at);
    } else if (!current.moved) {
      setNotice("");
    } else if (range) {
      onABChange(range);
      setNotice(
        `A ${range.start.toFixed(3)}초 · B ${range.end.toFixed(3)}초 지정됨`,
      );
    } else setNotice("0.1초 이상 드래그하세요.");
  }
  function cancelPointer(event: PointerEvent<HTMLElement>) {
    if (gesture.current?.id === event.pointerId) cancel();
  }
  function moveBoundary(
    label: "A" | "B",
    event: KeyboardEvent<HTMLButtonElement>,
  ) {
    if (!abSelection || gesture.current) return;
    const value = label === "A" ? abSelection.start : abSelection.end;
    const step = event.shiftKey ? 0.1 : 0.01;
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? limit
          : ["ArrowLeft", "ArrowDown"].includes(event.key)
            ? value - step
            : ["ArrowRight", "ArrowUp"].includes(event.key)
              ? value + step
              : null;
    if (next === null) return;
    event.preventDefault();
    const range = draggedRange(label, value, next, abSelection, limit);
    if (range) {
      onABEditStart();
      onABChange(range);
      setNotice(
        `A ${range.start.toFixed(3)}초 · B ${range.end.toFixed(3)}초 지정됨`,
      );
    }
  }
  return (
    <>
      <div
        className="waveform-track"
        ref={track}
        onPointerMove={update}
        onPointerUp={finish}
        onPointerCancel={cancelPointer}
        onLostPointerCapture={cancelPointer}
        onKeyDown={(event) => {
          if (event.key === "Escape" && gesture.current) {
            event.preventDefault();
            cancel();
          }
        }}
      >
        <svg
          viewBox={`${(view.start / duration) * 1000} 0 ${(view.width / duration) * 1000} 100`}
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          {selection && (
            <rect
              className="waveform-selection"
              x={(selection.start / duration) * 1000}
              y="0"
              width={((selection.end - selection.start) / duration) * 1000}
              height="100"
            />
          )}
          {shown && (
            <rect
              className="waveform-ab-selection"
              x={(shown.start / duration) * 1000}
              y="0"
              width={((shown.end - shown.start) / duration) * 1000}
              height="100"
            />
          )}
          <path d={path} className="waveform-peaks" />
          <line
            className="waveform-cursor"
            x1={(position / duration) * 1000}
            x2={(position / duration) * 1000}
            y1="0"
            y2="100"
          />
        </svg>
        <input
          type="range"
          min={view.start}
          max={view.end}
          step="0.01"
          value={seekPosition}
          aria-label="파형에서 재생 위치 이동"
          aria-valuetext={`${seekPosition.toFixed(1)}초 / ${duration.toFixed(1)}초`}
          onPointerDown={(event) => begin("new", event)}
          onChange={(event) => {
            if (!gesture.current) onSeek(Number(event.target.value));
          }}
        />
        {shown &&
          (["A", "B"] as const).map((label) => {
            const at = label === "A" ? shown.start : shown.end;
            return at >= view.start && at <= view.end ? (
              <button
                type="button"
                role="slider"
                className="waveform-marker"
                data-marker={label}
                key={label}
                style={{ left: `${((at - view.start) / view.width) * 100}%` }}
                aria-label={`${label} 경계`}
                aria-valuemin={label === "A" ? 0 : shown.start + MIN_AB_SECONDS}
                aria-valuemax={
                  label === "A" ? shown.end - MIN_AB_SECONDS : limit
                }
                aria-valuenow={at}
                aria-valuetext={`${at.toFixed(3)}초`}
                aria-orientation="horizontal"
                onPointerDown={(event) => begin(label, event)}
                onKeyDown={(event) => moveBoundary(label, event)}
              >
                {label}
              </button>
            ) : null;
          })}
      </div>
      <p
        className="waveform-drag-hint"
        role="status"
        aria-live={gesture.current ? "off" : "polite"}
      >
        {notice ||
          (abSelection
            ? `A ${abSelection.start.toFixed(3)}초 · B ${abSelection.end.toFixed(3)}초 지정됨`
            : "클릭해 이동 · 드래그해 A/B 지정 · 경계를 끌어 조절")}
      </p>
    </>
  );
}
