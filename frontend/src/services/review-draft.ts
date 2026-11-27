import type { Segment, SegmentDraft } from "../types";

export function draftChanged(draft: SegmentDraft, segment: Segment) {
  return (
    draft.text !== segment.text ||
    draft.speaker !== segment.speaker ||
    draft.status !== segment.status ||
    (!!draft.timing &&
      (draft.timing.start_ms !== segment.start_ms ||
        draft.timing.end_ms !== segment.end_ms))
  );
}

export function validDraftTiming(draft: SegmentDraft, durationMs = Infinity) {
  const t = draft.timing;
  return (
    !t ||
    (t.start_ms === null && t.end_ms === null) ||
    (Number.isSafeInteger(t.start_ms) &&
      Number.isSafeInteger(t.end_ms) &&
      t.start_ms! >= 0 &&
      t.end_ms! > t.start_ms! &&
      t.end_ms! <= durationMs)
  );
}
