import { memo, useEffect, useMemo, useState } from "react";
import type { AudioWaveform as WaveformData, ReviewContext } from "../types";
import { api } from "../services/api";
import {
  MAX_WAVEFORM_ZOOM,
  waveformWindow,
  type TimeRange,
} from "../services/audio-timeline";

function time(seconds: number) {
  const tenths = Math.floor(seconds * 10);
  return `${Math.floor(tenths / 600)}:${((tenths % 600) / 10).toFixed(1).padStart(4, "0")}`;
}

export function validWaveform(data: WaveformData, hash: string) {
  return (
    data?.version === 1 &&
    data.source_sha256 === hash &&
    Number.isFinite(data.duration_seconds) &&
    data.duration_seconds > 0 &&
    Array.isArray(data.peaks) &&
    data.peaks.length > 0 &&
    data.peaks.length <= 1200 &&
    data.peaks.every((p) => Number.isFinite(p) && p >= 0 && p <= 1)
  );
}

export default memo(function AudioWaveform({
  context,
  sourceHash,
  duration,
  position,
  selection,
  abSelection,
  onSeek,
}: {
  context: ReviewContext;
  sourceHash: string;
  duration: number;
  position: number;
  selection: { start: number; end: number } | null;
  abSelection?: TimeRange | null;
  onSeek: (seconds: number) => void;
}) {
  const [data, setData] = useState<WaveformData | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState(0);
  const view = waveformWindow(duration, zoom, offset);
  const seekPosition = Math.max(view.start, Math.min(view.end, position));
  function changeZoom(next: number) {
    const anchor =
      position >= view.start && position <= view.end
        ? position
        : (view.start + view.end) / 2;
    const window = waveformWindow(duration, next, 0);
    setZoom(window.zoom);
    setOffset(waveformWindow(duration, next, anchor - window.width / 2).start);
  }
  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort("timeout"), 55000);
    setData(null);
    setError("");
    void api
      .waveform(context, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        if (
          !validWaveform(result, sourceHash) ||
          Math.abs(result.duration_seconds - duration) >= 1
        )
          throw new Error("파형 정보를 확인할 수 없습니다.");
        setData(result);
      })
      .catch((e) => {
        if (controller.signal.aborted && controller.signal.reason !== "timeout")
          return;
        setError(
          controller.signal.aborted
            ? "파형 준비 시간이 초과됐습니다."
            : e instanceof Error
              ? e.message
              : "파형을 불러오지 못했습니다.",
        );
      })
      .finally(() => clearTimeout(timeout));
    return () => {
      clearTimeout(timeout);
      controller.abort();
    };
  }, [context.project_id, context.job_id, sourceHash, duration, attempt]);
  const path = useMemo(() => {
    if (!data) return "";
    // Peaks remain static while only the cursor and selection move.
    return data.peaks
      .map((peak, i) => {
        const x = (((i + 0.5) * 1000) / data.peaks.length).toFixed(2);
        const h = Math.max(0.4, peak * 43);
        return `M${x},${(50 - h).toFixed(2)}V${(50 + h).toFixed(2)}`;
      })
      .join("");
  }, [data]);
  const progress = Math.max(0, Math.min(1000, (position / duration) * 1000));
  return (
    <div className="audio-waveform" aria-label="음성 파형">
      {data ? (
        <>
          <div className="waveform-tools">
            <button
              className="button secondary"
              aria-label="파형 축소"
              disabled={zoom === 1}
              onClick={() => changeZoom(zoom / 2)}
            >
              −
            </button>
            <output aria-label="파형 배율">{zoom}×</output>
            <button
              className="button secondary"
              aria-label="파형 확대"
              disabled={zoom === MAX_WAVEFORM_ZOOM}
              onClick={() => changeZoom(zoom * 2)}
            >
              +
            </button>
            <button
              className="button text-button"
              onClick={() => {
                setZoom(1);
                setOffset(0);
              }}
            >
              전체 보기
            </button>
            <button
              className="button text-button"
              disabled={zoom === 1}
              onClick={() =>
                setOffset(
                  waveformWindow(duration, zoom, position - view.width / 2)
                    .start,
                )
              }
            >
              재생 위치 보기
            </button>
          </div>
          <div className="waveform-track">
            <svg
              viewBox={`${(view.start / duration) * 1000} 0 ${(view.width / duration) * 1000} 100`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              {selection && (
                <rect
                  className="waveform-selection"
                  x={(selection.start / duration) * 1000}
                  y="0"
                  width={((selection.end - selection.start) / duration) * 1000}
                  height="100"
                />
              )}
              {abSelection && (
                <rect
                  className="waveform-ab-selection"
                  x={(abSelection.start / duration) * 1000}
                  y="0"
                  width={
                    ((abSelection.end - abSelection.start) / duration) * 1000
                  }
                  height="100"
                />
              )}
              <path d={path} className="waveform-peaks" />
              <line
                className="waveform-cursor"
                x1={progress}
                x2={progress}
                y1="0"
                y2="100"
              />
            </svg>
            {abSelection &&
              (["A", "B"] as const).map((label) => {
                const at = label === "A" ? abSelection.start : abSelection.end;
                return at >= view.start && at <= view.end ? (
                  <span
                    className="waveform-marker"
                    data-marker={label}
                    key={label}
                    style={{
                      left: `${((at - view.start) / view.width) * 100}%`,
                    }}
                  >
                    {label}
                  </span>
                ) : null;
              })}
            <input
              type="range"
              min={view.start}
              max={view.end}
              step="0.01"
              value={seekPosition}
              aria-label="파형에서 재생 위치 이동"
              aria-valuetext={`${seekPosition.toFixed(1)}초 / ${duration.toFixed(1)}초`}
              onChange={(event) => onSeek(Number(event.target.value))}
            />
          </div>
          <div className="waveform-scale">
            <span>{time(view.start)}</span>
            <span>음성 파형</span>
            <span>{time(view.end)}</span>
          </div>
          {zoom > 1 && (
            <label className="waveform-pan">
              표시 구간
              <input
                type="range"
                aria-label="파형 표시 구간 이동"
                min="0"
                max={duration - view.width}
                step="0.001"
                value={view.start}
                onChange={(e) => setOffset(Number(e.target.value))}
              />
            </label>
          )}
        </>
      ) : error ? (
        <div className="waveform-fallback">
          <span role="status">{error}</span>
          <button
            className="button text-button"
            onClick={() => setAttempt((a) => a + 1)}
          >
            파형 다시 불러오기
          </button>
        </div>
      ) : (
        <p role="status">파형 준비 중…</p>
      )}
    </div>
  );
});
