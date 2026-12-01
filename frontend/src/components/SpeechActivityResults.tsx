import { useState } from "react";
import type { AudioCoverage } from "../types/audio-coverage";

type Details = Pick<
  AudioCoverage,
  | "engine"
  | "vad_mode"
  | "speech_interval_count"
  | "voice_intervals"
  | "voice_intervals_truncated"
  | "segmentation"
  | "duration_ms"
>;
const stamp = (ms: number) =>
  `${Math.floor(ms / 60000)}:${((ms / 1000) % 60).toFixed(1).padStart(4, "0")}`;
export default function SpeechActivityResults({
  data,
  disabled,
  onPlay,
}: {
  data: Details;
  disabled: boolean;
  onPlay: (range: { start_ms: number; end_ms: number }) => void;
}) {
  const [shown, setShown] = useState(10);
  return (
    <details>
      <summary>발화 검출·분할안</summary>
      <p>
        {data.engine?.name} {data.engine?.version} · 기준 {data.vad_mode} · 후보
        구간 {data.speech_interval_count}개
      </p>
      <p className="muted">
        잡음·음악을 발화로 잡거나 작고 짧은 발화를 놓칠 수 있습니다.
        화자·내용·정확도는 판정하지 않습니다. 분할안은 원본 전체를 보존하며 실제
        ASR에 적용하지 않았습니다.
      </p>
      {data.voice_intervals?.slice(0, shown).map(([start, end]) => (
        <button
          key={`${start}:${end}`}
          className="button secondary"
          disabled={disabled}
          onClick={() => onPlay({ start_ms: start, end_ms: end })}
        >
          {stamp(start)}–{stamp(end)} 발화 후보 듣기
        </button>
      ))}
      {(data.voice_intervals?.length || 0) > shown && (
        <button
          className="button secondary"
          onClick={() => setShown((n) => n + 10)}
        >
          발화 후보 더 보기
        </button>
      )}
      {data.voice_intervals_truncated && (
        <p>발화 후보 구간은 처음 200개까지 표시합니다.</p>
      )}
      {data.segmentation && (
        <>
          <p>
            분할안 {data.segmentation.chunks.length}개 · 최대{" "}
            {data.segmentation.max_chunk_ms / 1000}초 · 중첩{" "}
            {data.segmentation.overlap_ms / 1000}초 · 후보 내부 강제 경계{" "}
            {data.segmentation.forced_boundary_count}곳 · 무음 삭제 없음
          </p>
          <ul>
            {data.segmentation.chunks.slice(0, shown).map((piece) => (
              <li key={piece.index}>
                {piece.index + 1}번 · {stamp(piece.start_ms)}–
                {stamp(piece.end_ms)} ·{" "}
                {
                  {
                    recording_end: "녹음 끝",
                    vad_gap: "후보 사이",
                    forced_maximum: "최대 길이 경계",
                  }[piece.boundary_reason]
                }
                {piece.boundary_reason !== "recording_end" && (
                  <button
                    className="button secondary"
                    disabled={disabled}
                    onClick={() =>
                      onPlay({
                        start_ms: Math.max(0, piece.end_ms - 500),
                        end_ms: Math.min(data.duration_ms, piece.end_ms + 500),
                      })
                    }
                  >
                    {piece.index + 1}번 경계 듣기
                  </button>
                )}
              </li>
            ))}
          </ul>
          {data.segmentation.chunks.length > shown && (
            <button
              className="button secondary"
              onClick={() => setShown((n) => n + 10)}
            >
              분할안 더 보기
            </button>
          )}
        </>
      )}
    </details>
  );
}
