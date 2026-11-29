export interface AudioCoverage {
  version: 1;
  method: "rms_sound_intervals";
  source_sha256: string;
  result_sha256: string;
  threshold_db: -45 | -35 | -25;
  window_ms: number;
  minimum_silence_ms: number;
  minimum_gap_ms: number;
  duration_ms: number;
  structure_revision: number;
  segment_revisions: Record<string, number>;
  sound_interval_count: number;
  unknown_time_count: number;
  empty_text_count: number;
  candidate_count: number;
  candidate_duration_ms: number;
  candidates: { start_ms: number; end_ms: number }[];
  truncated: boolean;
}
