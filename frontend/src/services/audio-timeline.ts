export interface TimeRange {
  start: number;
  end: number;
}
export const MIN_AB_SECONDS = 0.1;
export const MAX_WAVEFORM_ZOOM = 16;

export function abRange(
  a: string,
  b: string,
  duration: number,
): TimeRange | null {
  if (!a.trim() || !b.trim()) return null;
  const start = Number(a),
    end = Number(b);
  if (
    ![start, end, duration].every(Number.isFinite) ||
    duration <= 0 ||
    start < 0 ||
    end > duration ||
    end - start < MIN_AB_SECONDS - 1e-8
  )
    return null;
  return { start, end };
}

export function waveformWindow(duration: number, zoom: number, offset: number) {
  const factor = Math.max(
    1,
    Math.min(MAX_WAVEFORM_ZOOM, Number.isFinite(zoom) ? zoom : 1),
  );
  const width = duration / factor;
  const start = Math.max(
    0,
    Math.min(duration - width, Number.isFinite(offset) ? offset : 0),
  );
  return { start, end: Math.min(duration, start + width), width, zoom: factor };
}

export function followedWaveformWindow(
  duration: number,
  zoom: number,
  offset: number,
  position: number,
) {
  const view = waveformWindow(duration, zoom, offset);
  if (
    view.zoom === 1 ||
    !Number.isFinite(position) ||
    !Number.isFinite(duration) ||
    duration <= 0
  )
    return view;
  const cursor = Math.max(0, Math.min(duration, position));
  const atEnd = Math.abs(view.end - duration) < 1e-7;
  if (cursor >= view.start && (cursor < view.end || atEnd)) return view;
  return waveformWindow(duration, zoom, cursor - view.width / 2);
}

export function inputSeconds(seconds: number) {
  // Do not round a B marker past the original audio duration.
  return String(Math.floor(Math.max(0, seconds) * 1000) / 1000);
}

export function pointerSeconds(
  x: number,
  left: number,
  pixels: number,
  view: TimeRange,
) {
  if (
    ![x, left, pixels, view.start, view.end].every(Number.isFinite) ||
    pixels <= 0 ||
    view.end <= view.start
  )
    return null;
  return (
    view.start +
    Math.max(0, Math.min(1, (x - left) / pixels)) * (view.end - view.start)
  );
}

export type ABDragKind = "new" | "A" | "B";
export function draggedRange(
  kind: ABDragKind,
  anchor: number,
  point: number,
  base: TimeRange | null,
  limit: number,
): TimeRange | null {
  if (![anchor, point, limit].every(Number.isFinite) || limit < MIN_AB_SECONDS)
    return null;
  const max = Math.floor(limit * 1000),
    minimum = MIN_AB_SECONDS * 1000;
  const ms = (value: number) =>
    Math.max(0, Math.min(max, Math.round(value * 1000)));
  let start: number, end: number;
  if (kind === "new")
    [start, end] = [
      Math.min(ms(anchor), ms(point)),
      Math.max(ms(anchor), ms(point)),
    ];
  else {
    if (!base || !abRange(String(base.start), String(base.end), limit))
      return null;
    start = ms(base.start);
    end = ms(base.end);
    if (kind === "A") start = Math.min(end - minimum, ms(point));
    else end = Math.max(start + minimum, ms(point));
  }
  if (start < 0 || end > max || end - start < minimum) return null;
  return { start: start / 1000, end: end / 1000 };
}
