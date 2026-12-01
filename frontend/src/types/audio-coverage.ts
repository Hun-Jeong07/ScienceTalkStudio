export interface AudioCoverage {
  version: 1;
  method: "rms_sound_intervals" | "webrtc_vad";
  source_sha256: string;
  result_sha256: string;
  threshold_db: -45 | -35 | -25 | null;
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
  vad_mode?: 0 | 1 | 2 | 3;
  engine?: {
    name: string;
    package: string;
    version: string;
    classifier: string;
    sample_rate: number;
    frame_ms: number;
    minimum_voiced_ms: number;
    minimum_silence_ms: number;
    padding_ms: number;
    external_calls: number;
  };
  speech_interval_count?: number;
  classified_voiced_ms?: number;
  voice_intervals?: [number, number][];
  voice_intervals_truncated?: boolean;
  segmentation?: {
    strategy: "webrtc_boundary_preview";
    max_chunk_ms: number;
    overlap_ms: number;
    preserves_full_recording: true;
    silence_removed: false;
    applied_to_asr: false;
    forced_boundary_count: number;
    chunks: {
      index: number;
      start_ms: number;
      end_ms: number;
      overlap_ms: number;
      boundary_reason: "recording_end" | "vad_gap" | "forced_maximum";
    }[];
  };
}
export type SpeechActivityReport = Required<
  Pick<
    AudioCoverage,
    | "version"
    | "source_sha256"
    | "duration_ms"
    | "vad_mode"
    | "engine"
    | "speech_interval_count"
    | "classified_voiced_ms"
    | "voice_intervals"
    | "voice_intervals_truncated"
    | "segmentation"
  >
> & {
  method: "webrtc_vad";
  project_id: string;
  job_id: string;
  decoded_duration_ms: number;
};
