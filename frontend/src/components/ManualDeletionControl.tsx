import { useState } from "react";
import type { Segment } from "../types";

export default function ManualDeletionControl({
  segment,
  disabled,
  onDelete,
}: {
  segment: Segment;
  disabled: boolean;
  onDelete: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <details className="settings-card">
      <summary>직접 추가 발화 삭제</summary>
      <p>목록에서 삭제하고 이력에 보관합니다. 삭제 후 되돌릴 수 있습니다.</p>
      <pre className="structure-preview" aria-label="삭제할 발화">
        {segment.speaker} · {segment.text}
      </pre>
      <button
        type="button"
        className="button secondary"
        disabled={disabled || busy}
        onClick={async () => {
          if (busy || disabled) return;
          setBusy(true);
          setError("");
          try {
            await onDelete();
          } catch (e) {
            setError(
              e instanceof Error ? e.message : "발화를 삭제하지 못했습니다.",
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "삭제 중…" : "이 발화 삭제"}
      </button>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </details>
  );
}
