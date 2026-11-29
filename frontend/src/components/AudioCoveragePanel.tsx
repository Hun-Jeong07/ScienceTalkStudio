import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { ReviewContext, Transcript } from "../types";
import type { AudioCoverage } from "../types/audio-coverage";
import ManualAdditionForm, {
  type ManualAdditionHandle,
} from "./ManualAdditionForm";
import type { ManualAddition } from "../services/manual-addition";

const stamp = (ms: number) =>
  `${Math.floor(ms / 60000)}:${((ms / 1000) % 60).toFixed(1).padStart(4, "0")}`;

export default function AudioCoveragePanel({
  context,
  transcript,
  disabled,
  onPlay,
  draftScope = `${context.project_id}:${context.job_id}:${context.run_id}`,
  onAdd,
}: {
  context: ReviewContext;
  transcript: Transcript;
  disabled: boolean;
  onPlay: (range: { start_ms: number; end_ms: number }) => void;
  draftScope?: string;
  onAdd?: (data: ManualAddition) => Promise<void>;
}) {
  const [threshold, setThreshold] =
    useState<AudioCoverage["threshold_db"]>(-35);
  const [result, setResult] = useState<AudioCoverage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [limit, setLimit] = useState(10);
  const controller = useRef<AbortController | null>(null);
  const addition = useRef<ManualAdditionHandle>(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function analyze() {
    if (busy || disabled) return;
    const transfer = new AbortController();
    controller.current = transfer;
    setBusy(true);
    setError("");
    setResult(null);
    setLimit(10);
    try {
      const report = await api.audioCoverage(
        context,
        threshold,
        transfer.signal,
      );
      if (transfer.signal.aborted) return;
      if (
        report.source_sha256 !== transcript.source?.source_sha256 ||
        report.result_sha256 !== transcript.source?.result_sha256 ||
        report.structure_revision !== (transcript.structure_revision || 0) ||
        Object.keys(report.segment_revisions).length !==
          transcript.segments.length ||
        transcript.segments.some(
          (s) => report.segment_revisions[s.id] !== s.revision,
        )
      ) {
        throw new Error(
          "저장본이 바뀌었습니다. 저장본 새로고침 후 다시 분석하세요.",
        );
      }
      setResult(report);
    } catch (e) {
      if (!transfer.signal.aborted)
        setError(e instanceof Error ? e.message : "분석하지 못했습니다.");
    } finally {
      if (!transfer.signal.aborted) setBusy(false);
    }
  }

  return (
    <details className="coverage-panel settings-card">
      <summary>음성 공백 확인</summary>
      <p className="muted">
        소리는 있지만 전사 시각으로 덮이지 않은 구간입니다. 잡음도 포함될 수
        있으니 직접 들어보세요.
      </p>
      <div className="coverage-actions">
        <label className="field">
          소리 감도
          <select
            aria-label="소리 감도"
            value={threshold}
            disabled={busy || disabled}
            onChange={(e) => {
              setThreshold(
                Number(e.target.value) as AudioCoverage["threshold_db"],
              );
              setResult(null);
              setError("");
            }}
          >
            <option value={-45}>작은 소리 포함</option>
            <option value={-35}>기본</option>
            <option value={-25}>큰 소리 중심</option>
          </select>
        </label>
        <button
          className="button secondary"
          disabled={busy || disabled}
          onClick={() => void analyze()}
        >
          {busy ? "분석 중…" : "공백 후보 분석"}
        </button>
      </div>
      {onAdd && (
        <button
          className="button secondary"
          disabled={busy || disabled}
          onClick={() => addition.current?.begin()}
        >
          발화 직접 추가
        </button>
      )}
      {disabled && (
        <p className="muted">
          초안 저장과 진행 중인 작업을 마친 뒤 분석하세요.
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {result && (
        <>
          <p role="status">
            {result.candidate_count
              ? `확인할 후보 ${result.candidate_count}개 · ${(result.candidate_duration_ms / 1000).toFixed(1)}초`
              : "현재 기준에서 공백 후보가 없습니다."}
          </p>
          <p className="muted">
            소리 기준 분석 · 발화 판정 아님 · 저장된 전사 시각과 비교
          </p>
          {(result.unknown_time_count > 0 || result.empty_text_count > 0) && (
            <p className="muted">
              시각 없는 발화 {result.unknown_time_count}개 · 빈 전사문{" "}
              {result.empty_text_count}개는 대조에서 제외했습니다.
            </p>
          )}
          <div className="coverage-candidates">
            {result.candidates.slice(0, limit).map((gap) => (
              <div
                key={`${gap.start_ms}:${gap.end_ms}`}
                className="coverage-actions"
              >
                <button
                  className="button secondary"
                  disabled={disabled}
                  onClick={() => onPlay(gap)}
                  aria-label={`${stamp(gap.start_ms)}–${stamp(gap.end_ms)} 공백 후보 듣기`}
                >
                  {stamp(gap.start_ms)}–{stamp(gap.end_ms)} · 듣기
                </button>
                {onAdd && (
                  <button
                    className="button secondary"
                    disabled={disabled}
                    onClick={() => addition.current?.begin(gap)}
                    aria-label={`${stamp(gap.start_ms)}–${stamp(gap.end_ms)} 발화 추가`}
                  >
                    발화 추가
                  </button>
                )}
              </div>
            ))}
          </div>
          {limit < result.candidates.length && (
            <button
              className="button secondary"
              onClick={() => setLimit(limit + 10)}
            >
              후보 더 보기
            </button>
          )}
          {result.truncated && (
            <p className="muted">
              처음 200개를 표시합니다. 감도를 조절하거나 전사 시각을 검토하세요.
            </p>
          )}
        </>
      )}
      {onAdd && (
        <ManualAdditionForm
          ref={addition}
          transcript={transcript}
          draftScope={draftScope}
          disabled={disabled}
          onSave={onAdd}
          onPlay={onPlay}
        />
      )}
    </details>
  );
}
