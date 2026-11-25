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

export function inputSeconds(seconds: number) {
  // Do not round a B marker past the original audio duration.
  return String(Math.floor(Math.max(0, seconds) * 1000) / 1000);
}
