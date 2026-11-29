import { forwardRef, useEffect, useImperativeHandle, useState } from "react";
import type { Transcript } from "../types";
import {
  manualAdditionKey,
  type ManualAddition,
} from "../services/manual-addition";

type Draft = Omit<ManualAddition, "start_ms" | "end_ms"> & {
  version: 1;
  start: string;
  end: string;
};
export interface ManualAdditionHandle {
  begin: (range?: { start_ms: number; end_ms: number }) => void;
}
const revisions = (transcript: Transcript) =>
  Object.fromEntries(transcript.segments.map((s) => [s.id, s.revision]));
function restore(key: string): Draft | null {
  try {
    const d = JSON.parse(localStorage.getItem(key) || "null");
    if (
      d?.version === 1 &&
      typeof d.request_id === "string" &&
      /^[0-9a-f-]{36}$/i.test(d.request_id) &&
      Number.isSafeInteger(d.structure_revision) &&
      d.structure_revision >= 0 &&
      d.segment_revisions &&
      typeof d.segment_revisions === "object" &&
      !Array.isArray(d.segment_revisions) &&
      Object.keys(d.segment_revisions).length <= 5000 &&
      Object.values(d.segment_revisions).every(
        (v) => Number.isSafeInteger(v) && Number(v) > 0,
      ) &&
      typeof d.text === "string" &&
      d.text.length <= 5000 &&
      typeof d.speaker === "string" &&
      d.speaker.length <= 30 &&
      typeof d.start === "string" &&
      d.start.length < 30 &&
      typeof d.end === "string" &&
      d.end.length < 30
    )
      return d;
  } catch {
    /* A broken draft must not block the editor. */
  }
  return null;
}
function milliseconds(value: string) {
  const n = Number(value) * 1000;
  return value.trim() &&
    Number.isFinite(n) &&
    Math.abs(n - Math.round(n)) < 0.00001
    ? Math.round(n)
    : null;
}

export default forwardRef<
  ManualAdditionHandle,
  {
    transcript: Transcript;
    draftScope: string;
    disabled: boolean;
    onSave: (data: ManualAddition) => Promise<void>;
    onPlay: (range: { start_ms: number; end_ms: number }) => void;
  }
>(function ManualAdditionForm(
  { transcript, draftScope, disabled, onSave, onPlay },
  ref,
) {
  const key = manualAdditionKey(draftScope);
  const [draft, setDraft] = useState<Draft | null>(() => restore(key));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [storageError, setStorageError] = useState("");
  useEffect(() => {
    try {
      if (draft) localStorage.setItem(key, JSON.stringify(draft));
      else localStorage.removeItem(key);
    } catch {
      setStorageError(
        "초안을 이 브라우저에 보관하지 못했습니다. 입력 내용을 복사해 두세요.",
      );
    }
  }, [draft, key]);
  useImperativeHandle(ref, () => ({
    begin: (range) => {
      if (disabled || busy) return;
      if (draft?.text.trim()) {
        setError("작성 중인 추가 발화를 먼저 저장하거나 초안을 지우세요.");
        return;
      }
      setError("");
      setDraft({
        version: 1,
        request_id: crypto.randomUUID(),
        structure_revision: transcript.structure_revision || 0,
        segment_revisions: revisions(transcript),
        text: "",
        speaker: "화자 미지정",
        start: range ? String(range.start_ms / 1000) : "",
        end: range ? String(range.end_ms / 1000) : "",
      });
    },
  }));
  if (!draft) return null;
  const current = revisions(transcript);
  const outdated =
    draft.structure_revision !== (transcript.structure_revision || 0) ||
    Object.keys(current).length !==
      Object.keys(draft.segment_revisions).length ||
    Object.keys(current).some(
      (id) => current[id] !== draft.segment_revisions[id],
    );
  const start = milliseconds(draft.start),
    end = milliseconds(draft.end);
  const timingValid =
    start !== null &&
    end !== null &&
    start >= 0 &&
    end > start &&
    end <= (transcript.audio?.duration_seconds || 0) * 1000;
  const overlap =
    timingValid &&
    transcript.segments.some(
      (s) =>
        s.text.trim() &&
        s.start_ms !== null &&
        s.end_ms !== null &&
        s.start_ms < end! &&
        start! < s.end_ms,
    );
  const locked = disabled || busy;
  function change(values: Partial<Draft>) {
    setDraft((old) =>
      old ? { ...old, ...values, request_id: crypto.randomUUID() } : old,
    );
    setError("");
  }
  return (
    <form
      className="manual-addition"
      aria-label="누락 발화 추가"
      onSubmit={(event) => {
        event.preventDefault();
        if (
          locked ||
          outdated ||
          !timingValid ||
          overlap ||
          !draft.text.trim() ||
          !draft.speaker.trim()
        )
          return;
        setBusy(true);
        setError("");
        void onSave({
          request_id: draft.request_id,
          structure_revision: draft.structure_revision,
          segment_revisions: draft.segment_revisions,
          text: draft.text,
          speaker: draft.speaker,
          start_ms: start!,
          end_ms: end!,
        })
          .then(() => {
            try {
              localStorage.removeItem(key);
            } catch {}
            setDraft(null);
          })
          .catch((e) =>
            setError(
              e instanceof Error
                ? e.message
                : "추가 발화를 저장하지 못했습니다.",
            ),
          )
          .finally(() => setBusy(false));
      }}
    >
      <h3>누락 발화 추가</h3>
      <p className="muted">
        직접 들은 내용을 입력하세요. 원문과 구분해 검토 전으로 저장합니다.
      </p>
      {outdated && (
        <div role="alert" className="error">
          <p>저장본이 바뀌었습니다. 추가 초안은 보관했습니다.</p>
          <button
            type="button"
            className="button secondary"
            disabled={locked}
            onClick={() =>
              change({
                structure_revision: transcript.structure_revision || 0,
                segment_revisions: current,
              })
            }
          >
            최신 저장본으로 시각 확인
          </button>
        </div>
      )}
      <fieldset disabled={locked}>
        <label className="field">
          추가 화자
          <input
            maxLength={30}
            value={draft.speaker}
            onChange={(e) => change({ speaker: e.target.value })}
          />
        </label>
        <label className="field">
          추가 발화
          <textarea
            maxLength={5000}
            value={draft.text}
            onChange={(e) => change({ text: e.target.value })}
          />
        </label>
        <div className="coverage-actions">
          <label className="field">
            추가 시작(초)
            <input
              type="number"
              step="0.001"
              min="0"
              value={draft.start}
              onChange={(e) => change({ start: e.target.value })}
            />
          </label>
          <label className="field">
            추가 종료(초)
            <input
              type="number"
              step="0.001"
              min="0"
              value={draft.end}
              onChange={(e) => change({ end: e.target.value })}
            />
          </label>
        </div>
      </fieldset>
      {!timingValid && (
        <p className="muted">원본 범위 안에서 시작·종료 시각을 입력하세요.</p>
      )}
      {overlap && <p className="error">기존 발화와 시각이 겹칩니다.</p>}
      {(error || storageError) && (
        <p role="alert" className="error">
          {error || storageError}
        </p>
      )}
      <div className="coverage-actions">
        <button
          type="button"
          className="button secondary"
          disabled={locked || !timingValid}
          onClick={() => onPlay({ start_ms: start!, end_ms: end! })}
        >
          입력 구간 듣기
        </button>
        <button
          className="button primary"
          disabled={
            locked ||
            outdated ||
            !timingValid ||
            overlap ||
            !draft.text.trim() ||
            !draft.speaker.trim()
          }
        >
          {busy ? "추가 저장 중…" : "발화 추가 저장"}
        </button>
        <button
          type="button"
          className="button secondary"
          disabled={locked}
          onClick={() => {
            setDraft(null);
            setError("");
          }}
        >
          추가 초안 지우기
        </button>
      </div>
    </form>
  );
});
