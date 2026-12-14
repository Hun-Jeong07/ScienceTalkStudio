import type { OriginalAudioInfo, Segment } from "../types";

export function segmentRange(
  segment: Pick<Segment, "start_ms" | "end_ms">,
  duration: number,
) {
  const { start_ms: start, end_ms: end } = segment;
  if (
    start === null ||
    end === null ||
    !Number.isFinite(start) ||
    !Number.isFinite(end) ||
    start < 0 ||
    end <= start ||
    !Number.isFinite(duration) ||
    duration <= 0 ||
    start / 1000 >= duration
  )
    return null;
  return { start: start / 1000, end: Math.min(end / 1000, duration) };
}

export function validateAudioInfo(info: OriginalAudioInfo, hash: string) {
  if (
    !Number.isSafeInteger(info.size_bytes) ||
    info.size_bytes <= 0 ||
    !Number.isFinite(info.duration_seconds) ||
    info.duration_seconds <= 0 ||
    !["mp3", "wav"].includes(info.format) ||
    !/^[a-f0-9]{64}$/.test(hash)
  )
    throw new Error("원본 음성 메타데이터 또는 SHA-256 정보가 올바르지 않습니다.");
}
