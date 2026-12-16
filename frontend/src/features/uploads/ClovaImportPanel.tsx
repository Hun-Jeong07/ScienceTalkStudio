import { useEffect, useRef, useState } from "react";
import { api } from "../../services/api";
import type { ClovaImportPreview, ReviewContext } from "../../types";

const clock = (ms: number) => {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

export default function ClovaImportPanel({
  context,
  onImported,
}: {
  context: ReviewContext;
  onImported: () => Promise<void>;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ClovaImportPreview | null>(null);
  const [sheet, setSheet] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const previewRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    previewRequest.current?.abort();
    setFile(null);
    setPreview(null);
    setSheet("");
    setConfirmed(false);
    setError("");
    setMessage("");
    return () => previewRequest.current?.abort();
  }, [context.project_id, context.job_id, context.run_id]);

  async function inspect() {
    if (!file) return;
    setBusy(true);
    setError("");
    setMessage("");
    previewRequest.current?.abort();
    const controller = new AbortController();
    previewRequest.current = controller;
    try {
      const next = await api.previewClovaImport(context, file, controller.signal);
      setPreview(next);
      setSheet(next.sheets[0]?.name || "");
      setConfirmed(false);
    } catch (cause) {
      setPreview(null);
      setError(cause instanceof Error ? cause.message : "엑셀을 확인하지 못했습니다.");
    } finally {
      if (previewRequest.current === controller) previewRequest.current = null;
      setBusy(false);
    }
  }

  async function confirm() {
    if (!file || !preview || !sheet || !confirmed) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api.confirmClovaImport(context, file, preview, sheet);
      await onImported();
      setMessage("클로바노트 원본과 정규화 결과를 세 번째 전사 결과로 저장했습니다.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "클로바노트 결과를 가져오지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  const selected = preview?.sheets.find((item) => item.name === sheet);
  return (
    <details className="clova-import-panel">
      <summary>클로바노트 엑셀 결과 추가</summary>
      <p className="muted">현재 MP3와 같은 녹음에서 내보낸 파일만 추가하세요. B열 발화자·C열 시각·D열 발화를 읽으며 원문은 고치지 않습니다.</p>
      <label className="field">
        클로바노트 .xlsx
        <input
          type="file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          disabled={busy}
          onChange={(event) => {
            previewRequest.current?.abort();
            setFile(event.target.files?.[0] || null);
            setPreview(null);
            setConfirmed(false);
            setMessage("");
          }}
        />
      </label>
      <button className="button secondary" disabled={!file || busy} onClick={() => void inspect()}>
        {busy ? "확인 중…" : "엑셀 구조 확인"}
      </button>
      {preview && (
        <div className="clova-import-preview">
          <label className="field">
            전사 시트
            <select value={sheet} disabled={busy} onChange={(event) => setSheet(event.target.value)}>
              {preview.sheets.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
            </select>
          </label>
          {selected && (
            <p>
              발화 {selected.utterance_count}개 · 화자 {selected.speaker_count}명 · {clock(selected.first_start_ms)}–{clock(selected.last_start_ms)}
              {!selected.within_audio_duration && <strong className="error"> · 원본 음성 길이 초과</strong>}
            </p>
          )}
          <label className="review-check">
            <input type="checkbox" checked={confirmed} disabled={busy} onChange={(event) => setConfirmed(event.target.checked)} />
            이 시트가 현재 MP3와 같은 녹음임을 확인했습니다.
          </label>
          <button
            className="button primary"
            disabled={busy || !confirmed || !selected?.within_audio_duration}
            onClick={() => void confirm()}
          >
            세 번째 전사 결과로 저장
          </button>
        </div>
      )}
      {error && <p role="alert" className="error">{error}</p>}
      {message && <p role="status" className="success">{message}</p>}
    </details>
  );
}
