import { useState } from "react";
import type { Segment, StructureUndo } from "../types";

export default function StructureUndoControl({
  candidate,
  segments,
  disabled,
  onUndo,
}: {
  candidate?: StructureUndo | null;
  segments: Segment[];
  disabled: boolean;
  onUndo: (id: string) => Promise<void>;
}) {
  const [error, setError] = useState("");
  const changed = !!candidate?.current_segments.some(
    (s) =>
      segments.find((current) => current.id === s.id)?.revision !== s.revision,
  );
  const reason =
    candidate?.blocked_reason ||
    (changed ? "분할·병합 후 대상 발화가 변경되어 되돌릴 수 없습니다." : "");
  const label =
    candidate?.operation === "SPLIT"
      ? "마지막 분할 되돌리기"
      : "마지막 병합 되돌리기";
  return (
    <details className="structure-undo settings-card">
      <summary>분할·병합 되돌리기</summary>
      {candidate?.event_id ? (
        <>
          <p>
            변경 전 발화 {candidate.restored_segments.length}개를 복원합니다.
            이후 수정이 있으면 되돌릴 수 없습니다.
          </p>
          <div className="structure-preview" aria-label="되돌리기 미리보기">
            {candidate.restored_segments.map((s) => (
              <pre key={s.id}>
                {s.speaker} · {s.text}
              </pre>
            ))}
          </div>
          {reason && (
            <p role="status" className="muted">
              {reason}
            </p>
          )}
          <button
            className="button secondary"
            disabled={disabled || !candidate.can_undo || changed}
            onClick={async () => {
              setError("");
              try {
                await onUndo(candidate.event_id!);
              } catch (e) {
                setError(
                  e instanceof Error ? e.message : "되돌리지 못했습니다.",
                );
              }
            }}
          >
            {label}
          </button>
        </>
      ) : (
        <p className="muted">
          {candidate?.blocked_reason || "되돌릴 분할·병합이 없습니다."}
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </details>
  );
}
