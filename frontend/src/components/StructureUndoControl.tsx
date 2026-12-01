import { useState } from "react";
import type { Segment, StructureUndo, StructureRedo } from "../types";

type SharedProps = {
  segments: Segment[];
  disabled: boolean;
};

function StructureActionControl({
  candidate,
  segments,
  disabled,
  onApply,
  redo,
  canApply,
}: {
  candidate?: Omit<StructureUndo, "can_undo"> | null;
  onApply: (id: string) => Promise<void>;
  redo: boolean;
  canApply: boolean;
} & SharedProps) {
  const [error, setError] = useState("");
  const changed = !!candidate?.current_segments.some(
    (s) =>
      segments.find((current) => current.id === s.id)?.revision !== s.revision,
  );
  const reason =
    candidate?.blocked_reason ||
    (changed
      ? redo
        ? "되돌린 후 대상 발화가 변경되어 다시 실행할 수 없습니다."
        : "분할·병합 후 대상 발화가 변경되어 되돌릴 수 없습니다."
      : "");
  const action = redo ? "다시 실행" : "되돌리기";
  const label =
    candidate?.operation === "DEDUPLICATE" ||
    candidate?.operation === "RESTORE_DUPLICATE"
      ? `${candidate.operation === "DEDUPLICATE" ? "중복 제외" : "중복 복원"} ${action}`
      : candidate?.operation === "RESTORE"
        ? redo
          ? "발화 다시 복원"
          : "복원한 발화 다시 삭제"
        : candidate?.operation === "DELETE"
          ? redo
            ? "발화 다시 삭제"
            : "삭제한 발화 복원"
          : candidate?.operation === "INSERT"
            ? redo
              ? "추가한 발화 다시 실행"
              : "추가한 발화 되돌리기"
            : redo
              ? candidate?.operation === "SPLIT"
                ? "분할 다시 실행"
                : "병합 다시 실행"
              : candidate?.operation === "SPLIT"
                ? "마지막 분할 되돌리기"
                : "마지막 병합 되돌리기";
  return (
    <details className="structure-undo settings-card">
      <summary>
        {candidate?.operation === "DEDUPLICATE" ||
        candidate?.operation === "RESTORE_DUPLICATE"
          ? "경계 중복 처리"
          : candidate?.operation === "RESTORE"
            ? "발화 복원"
            : candidate?.operation === "DELETE"
              ? "발화 삭제"
              : candidate?.operation === "INSERT"
                ? "발화 추가"
                : "분할·병합"}{" "}
        {action}
      </summary>
      {candidate?.event_id ? (
        <>
          <p>
            {candidate.restored_segments.length
              ? `발화 ${candidate.restored_segments.length}개를 복원합니다.`
              : candidate.operation === "DEDUPLICATE" ||
                  candidate.operation === "RESTORE_DUPLICATE"
                ? "선택한 경계 중복 처리를 다시 적용합니다."
                : "직접 추가한 발화를 목록에서 제외합니다."}{" "}
            이후 수정이 있으면 실행할 수 없습니다.
          </p>
          <div className="structure-preview" aria-label={`${action} 미리보기`}>
            {(candidate.restored_segments.length
              ? candidate.restored_segments
              : candidate.current_segments
            ).map((s) => (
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
            disabled={disabled || !canApply || changed}
            onClick={async () => {
              setError("");
              try {
                await onApply(candidate.event_id!);
              } catch (e) {
                setError(
                  e instanceof Error ? e.message : `${action}에 실패했습니다.`,
                );
              }
            }}
          >
            {label}
          </button>
        </>
      ) : (
        <p className="muted">
          {candidate?.blocked_reason ||
            (redo
              ? "다시 실행할 분할·병합이 없습니다."
              : "되돌릴 분할·병합이 없습니다.")}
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

export default function StructureUndoControl({
  candidate,
  onUndo,
  ...props
}: SharedProps & {
  candidate?: StructureUndo | null;
  onUndo: (id: string) => Promise<void>;
}) {
  return (
    <StructureActionControl
      {...props}
      candidate={candidate}
      canApply={!!candidate?.can_undo}
      onApply={onUndo}
      redo={false}
    />
  );
}

export function StructureRedoControl({
  candidate,
  onRedo,
  ...props
}: SharedProps & {
  candidate?: StructureRedo | null;
  onRedo: (id: string) => Promise<void>;
}) {
  return (
    <StructureActionControl
      {...props}
      candidate={candidate}
      canApply={!!candidate?.can_redo}
      onApply={onRedo}
      redo
    />
  );
}
