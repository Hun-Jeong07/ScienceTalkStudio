import type { OriginalAudioInfo } from "../types";

export default function AudioMetadata({ audio }: { audio: OriginalAudioInfo }) {
  const bitrate = (value?: number | null) =>
    value
      ? `${(value / 1000).toFixed(2)} kbps (${value.toLocaleString()} bps)`
      : "미상";
  return (
    <details className="audio-metadata">
      <summary>녹음 정보</summary>
      <ul>
        <li>
          형식 / 코덱: {audio.format.toUpperCase()} / {audio.codec || "미상"}
        </li>
        <li>
          길이: {audio.duration_seconds.toFixed(3)}초 · 크기:{" "}
          {audio.size_bytes.toLocaleString()}바이트
        </li>
        <li>
          샘플레이트 / 채널: {audio.sample_rate?.toLocaleString() || "미상"} Hz
          / {audio.channels ?? "미상"}
        </li>
        <li>오디오 스트림 비트레이트: {bitrate(audio.stream_bitrate_bps)}</li>
        <li>
          파일 전체 평균 비트레이트: {bitrate(audio.container_bitrate_bps)}
        </li>
        <li>
          기록한 참여 인원:{" "}
          {audio.participant_count == null
            ? "미상"
            : `${audio.participant_count}명`}
        </li>
      </ul>
      <p className="muted">
        비트레이트는 FFprobe 보고값, 참여 인원은 업로드 시 연구자가 기록한
        값입니다.
      </p>
    </details>
  );
}
