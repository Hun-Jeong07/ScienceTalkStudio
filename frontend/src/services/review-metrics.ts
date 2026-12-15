import type { Segment } from "../types";

function timeline(intervals: [number, number][]) {
  const events = new Map<number, number>();
  for (const [start, end] of intervals) {
    events.set(start, (events.get(start) || 0) + 1);
    events.set(end, (events.get(end) || 0) - 1);
  }
  let covered = 0,
    overlap = 0,
    active = 0,
    previous = 0;
  for (const [point, change] of [...events].sort(([a], [b]) => a - b)) {
    if (active) covered += point - previous;
    if (active > 1) overlap += point - previous;
    active += change;
    previous = point;
  }
  return { covered, overlap };
}
export function reviewMetrics(segments: Segment[], durationSeconds?: number) {
  const ms =
    durationSeconds !== undefined &&
    Number.isFinite(durationSeconds) &&
    durationSeconds > 0
      ? Math.floor(durationSeconds * 1000)
      : 0;
  const duration = ms > 0 ? ms : null;
  const statuses = { REVIEWED: 0, NEEDS_REVIEW: 0, UNRESOLVED: 0 };
  const intervals: [number, number][] = [],
    reviewed: [number, number][] = [];
  let unknown = 0,
    coarse = 0,
    empty = 0,
    changed = 0,
    manual = 0;
  for (const s of segments) {
    statuses[s.status]++;
    if (s.text !== s.original_text) changed++;
    if (s.manually_added) manual++;
    if (!s.text.trim()) {
      empty++;
      continue;
    }
    const a = s.start_ms,
      b = s.end_ms;
    if (
      a === null ||
      b === null ||
      !Number.isInteger(a) ||
      !Number.isInteger(b) ||
      a < 0 ||
      b <= a ||
      (duration !== null && b > duration)
    ) {
      unknown++;
      continue;
    }
    intervals.push([a, b]);
    if (s.status === "REVIEWED") reviewed.push([a, b]);
    if (s.timestamp_source === "chunk") coarse++;
  }
  const all = timeline(intervals),
    human = timeline(reviewed);
  const priorityCounts = { high: 0, normal: 0, low: 0 };
  const reviewedByPriority = { high: 0, normal: 0, low: 0 };
  let speakerConfirmed = 0;
  for (const s of segments) {
    const level = s.priority || "low";
    priorityCounts[level]++;
    if (s.status === "REVIEWED") reviewedByPriority[level]++;
    if (s.review_dimensions?.speaker === "CONFIRMED") speakerConfirmed++;
  }
  return {
    scope: "active_saved_segments",
    segment_count: segments.length,
    statuses,
    reviewed_fraction: segments.length
      ? statuses.REVIEWED / segments.length
      : null,
    empty_text_count: empty,
    text_changed_count: changed,
    reviewed_segment_count: statuses.REVIEWED,
    speaker_confirmed_count: speakerConfirmed,
    priority_counts: priorityCounts,
    reviewed_by_priority: reviewedByPriority,
    manually_added_count: manual,
    time: {
      denominator: "full_recording_ms",
      recording_ms: duration,
      timed_nonempty_count: intervals.length,
      unknown_or_invalid_time_count: unknown,
      coarse_timed_count: coarse,
      transcript_covered_ms: all.covered,
      overlap_ms: all.overlap,
      reviewed_covered_ms: human.covered,
      reviewed_coverage_fraction: duration ? human.covered / duration : null,
    },
  };
}
