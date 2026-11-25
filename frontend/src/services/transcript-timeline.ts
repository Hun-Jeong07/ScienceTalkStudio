import type { Segment } from "../types";

export interface PlaybackCursor {
  segmentId: string | null;
  playing: boolean;
}
type Entry = {
  id: string;
  start: number;
  end: number;
  order: number;
  maxEnd: number;
};
export function transcriptTimeline(
  segments: Pick<Segment, "id" | "start_ms" | "end_ms">[],
): Entry[] {
  const entries = segments
    .flatMap((segment, order) => {
      const { start_ms: start, end_ms: end } = segment;
      return start !== null &&
        end !== null &&
        Number.isFinite(start) &&
        Number.isFinite(end) &&
        start >= 0 &&
        end > start
        ? [{ id: segment.id, start, end, order, maxEnd: end }]
        : [];
    })
    .sort((a, b) => a.start - b.start || b.order - a.order);
  let maxEnd = 0;
  for (const entry of entries) {
    maxEnd = Math.max(maxEnd, entry.end);
    entry.maxEnd = maxEnd;
  }
  return entries;
}

export function currentSegment(
  entries: Entry[],
  seconds: number,
): string | null {
  if (!Number.isFinite(seconds) || seconds < 0) return null;
  const ms = seconds * 1000;
  let left = 0,
    right = entries.length;
  while (left < right) {
    const middle = (left + right) >>> 1;
    if (entries[middle].start <= ms) left = middle + 1;
    else right = middle;
  }
  // Latest start wins; ties use original transcript order. End is exclusive.
  for (
    let index = left - 1;
    index >= 0 && entries[index].maxEnd > ms;
    index--
  ) {
    if (entries[index].end > ms) return entries[index].id;
  }
  return null;
}

export function followTranscriptRow(list: HTMLElement, row: HTMLElement) {
  if (!list.clientHeight) return;
  const viewport = list.getBoundingClientRect(),
    target = row.getBoundingClientRect();
  if (target.top >= viewport.top + 8 && target.bottom <= viewport.bottom - 8)
    return;
  const top =
    list.scrollTop +
    target.top -
    viewport.top -
    Math.max(0, (list.clientHeight - target.height) / 2);
  const targetTop = Math.max(
    0,
    Math.min(list.scrollHeight - list.clientHeight, top),
  );
  if (Math.abs(targetTop - list.scrollTop) < 0.5) return;
  list.scrollTo({
    top: targetTop,
    behavior: "auto",
  });
}
