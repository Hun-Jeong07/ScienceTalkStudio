import { useEffect, useRef, useState } from "react";
import { api } from "../../services/api";
import type { AudioJob, Segment } from "../../types";
import type { SpeechActivityReport } from "../../types/audio-coverage";
import OriginalAudio, {
  type AudioPlayback,
} from "../../components/OriginalAudio";
import SpeechActivityResults from "../../components/SpeechActivityResults";

const noSegments: Segment[] = [];
const ignorePlayback = () => {};
export default function SpeechAnalysisPanel({ job }: { job: AudioJob }) {
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [mode, setMode] = useState<0 | 1 | 2 | 3>(1);
  const [report, setReport] = useState<SpeechActivityReport | null>(null);
  const request = useRef<AbortController | null>(null);
  const playback = useRef<AudioPlayback>(null);
  const [player, setPlayer] = useState(false);
  const pending = useRef<{ start_ms: number; end_ms: number } | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!open) {
      request.current?.abort();
      setBusy(false);
      setPlayer(false);
    }
  }, [open]);
  useEffect(() => {
    if (player && pending.current) {
      playback.current?.playRange(pending.current);
      pending.current = null;
    }
  }, [player]);
  function play(range: { start_ms: number; end_ms: number }) {
    if (player) playback.current?.playRange(range);
    else {
      pending.current = range;
      setPlayer(true);
    }
  }
  async function analyze() {
    if (busy) return;
    const controller = new AbortController();
    request.current?.abort();
    request.current = controller;
    setBusy(true);
    setError("");
    setReport(null);
    try {
      const data = await api.speechActivity(
        { project_id: job.project_id, job_id: job.id },
        mode,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      if (
        data.project_id !== job.project_id ||
        data.job_id !== job.id ||
        data.source_sha256 !== job.sha256 ||
        data.vad_mode !== mode ||
        data.method !== "webrtc_vad" ||
        data.engine.name !== "WebRTC VAD" ||
        !data.segmentation.preserves_full_recording ||
        data.segmentation.applied_to_asr
      )
        throw new Error(
          "음성 출처나 분석 기준이 다릅니다. 작업을 새로 불러오세요.",
        );
      setReport(data);
    } catch (e) {
      if (!controller.signal.aborted)
        setError(e instanceof Error ? e.message : "음성 분석 실패");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  function download() {
    if (!report) return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "sciencetalk-speech-analysis.json";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <details
      className="settings-card"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>전사 전처리 도움 · 원본 듣기·발화 분석</summary>
      {open && (
        <>
          <div className="coverage-actions">
            <button
              className="button secondary"
              disabled={busy || !job.audio}
              onClick={() =>
                play({
                  start_ms: 0,
                  end_ms: Math.floor(job.audio!.duration_seconds * 1000),
                })
              }
            >
              이 녹음 듣기
            </button>
            <label className="field">
              발화 검출 기준
              <select
                value={mode}
                disabled={busy}
                onChange={(e) => {
                  setMode(Number(e.target.value) as 0 | 1 | 2 | 3);
                  setReport(null);
                  setError("");
                }}
              >
                <option value={0}>0 · 덜 엄격</option>
                <option value={1}>1 · 기본</option>
                <option value={2}>2 · 엄격</option>
                <option value={3}>3 · 더 엄격</option>
              </select>
            </label>
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => void analyze()}
            >
              {busy ? "로컬 분석 중…" : "로컬 발화 분석"}
            </button>
            {busy && (
              <button
                className="button secondary"
                onClick={() => {
                  request.current?.abort();
                  setBusy(false);
                }}
              >
                분석 응답 취소
              </button>
            )}
          </div>
          <p className="muted">
            이 서버의 CPU에서 분석합니다. 음성을 외부로 보내거나 전사를 접수하지
            않습니다.
          </p>
          {player && job.audio && (
            <OriginalAudio
              ref={playback}
              context={{ project_id: job.project_id, job_id: job.id }}
              info={{
                ...job.audio,
                size_bytes: job.size_bytes,
                participant_count: job.participant_count,
              }}
              sourceHash={job.sha256}
              segments={noSegments}
              onPlaybackChange={ignorePlayback}
            />
          )}
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          {report && (
            <>
              <p role="status">
                발화 후보 {report.speech_interval_count}개 · 로컬 분석 완료
              </p>
              <SpeechActivityResults
                key={`${report.source_sha256}:${report.vad_mode}`}
                data={report}
                disabled={busy}
                onPlay={play}
              />
              <button
                className="button secondary"
                disabled={busy}
                onClick={download}
              >
                발화 분석 JSON
              </button>
            </>
          )}
        </>
      )}
    </details>
  );
}
