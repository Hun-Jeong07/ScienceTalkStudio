import type { DuplicateReport, Segment, Transcript } from "../types";
export const duplicateContext = { project_id: "p", job_id: "j", run_id: "r" };
const segment = (
  id: string,
  text: string,
  start: number,
  end: number,
): Segment => ({
  id,
  text,
  original_text: text,
  speaker: id,
  start_ms: start,
  end_ms: end,
  timestamp_source: "provider",
  status: "NEEDS_REVIEW",
  agreement: "SINGLE_PROVIDER",
  revision: 1,
  candidates: [{ provider: "cloudflare", text }],
  source_segment_ids: [id],
  reasons: [],
  reviewed_by: null,
});
export const duplicateTranscript: Transcript = {
  id: "r",
  title: "합성 경계",
  mode: "live",
  writable: true,
  structure_revision: 0,
  edits: [],
  source: {
    provider: "cloudflare",
    model: "offline",
    source_sha256: "audio",
    result_sha256: "result",
  },
  audio: { format: "wav", duration_seconds: 60, size_bytes: 4 },
  segments: [
    segment("left", "앞 설명 아니야 3 kg", 27300, 27500),
    segment("right", "아니야 3 kg 뒤 설명", 27300, 27500),
  ],
};
export const duplicateReport: DuplicateReport = {
  algorithm_version: 2,
  automatically_removed: false,
  candidate_limit: 1000,
  boundary_segment_limit: 20,
  maximum_segment_characters: 5000,
  candidate_limit_reached: false,
  source_sha256: "audio",
  result_sha256: "result",
  structure_revision: 0,
  segment_revisions: { left: 1, right: 1 },
  items: [
    {
      candidate_id: "candidate",
      matched_text: "아니야 3 kg",
      reason: "verbatim_suffix_prefix",
      start_ms: 27300,
      end_ms: 27500,
      left: duplicateTranscript.segments[0],
      right: duplicateTranscript.segments[1],
      left_after_text: "앞 설명 ",
      right_after_text: " 뒤 설명",
      can_resolve: true,
      blocked_reason: "",
    },
  ],
  excluded: [],
};
export const duplicateAfter: Transcript = {
  ...duplicateTranscript,
  structure_revision: 1,
  segments: [
    duplicateTranscript.segments[0],
    {
      ...duplicateTranscript.segments[1],
      id: "replacement",
      text: " 뒤 설명",
      source_segment_ids: ["right"],
    },
  ],
  structure_undo: {
    event_id: "exclusion",
    operation: "DEDUPLICATE",
    can_undo: true,
    blocked_reason: "",
    current_segments: [],
    restored_segments: [duplicateTranscript.segments[1]],
  },
};
export const duplicateExcluded: DuplicateReport = {
  ...duplicateReport,
  structure_revision: 1,
  segment_revisions: { left: 1, replacement: 1 },
  items: [
    {
      ...duplicateReport.items[0],
      can_resolve: false,
      blocked_reason: "이미 처리한 후보",
    },
  ],
  excluded: [
    {
      segment: { ...duplicateTranscript.segments[1], revision: 2 },
      exclusion_event_id: "exclusion",
      excluded_at: "2026-12-01T00:00:00Z",
      excluded_by: "연구자",
      replacement_segments: [duplicateAfter.segments[1]],
      can_restore: true,
      blocked_reason: "",
    },
  ],
};
