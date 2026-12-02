import { useEffect, useRef, useState } from "react";
import type { ReviewContext, Transcript } from "../types";
import type {
  SnapshotInput,
  SnapshotPage,
  SnapshotRow,
  SnapshotView,
  SnapshotHistory,
} from "../types/snapshots";
import { api } from "../services/api";
import { useRetentionTask } from "../features/retention/useRetentionTask";

export default function SnapshotPanel({
  context,
  transcript,
  onCreate,
  disabled = false,
}: {
  context: ReviewContext;
  transcript?: Transcript;
  onCreate?: (input: SnapshotInput) => Promise<SnapshotRow>;
  disabled?: boolean;
}) {
  const task = useRetentionTask();
  const [page, setPage] = useState<SnapshotPage | null>(null),
    [label, setLabel] = useState("");
  const [view, setView] = useState<SnapshotView | null>(null),
    [history, setHistory] = useState<SnapshotHistory | null>(null);
  const [visible, setVisible] = useState(200);
  const [download, setDownload] = useState<{
    url: string;
    filename: string;
  } | null>(null);
  const downloadUrl = useRef<string | null>(null);
  useEffect(
    () => () => {
      if (downloadUrl.current) URL.revokeObjectURL(downloadUrl.current);
    },
    [],
  );
  const ready =
    !!transcript?.segments.length &&
    transcript.segments.every(
      (s) => s.status === "REVIEWED" && !!s.reviewed_by && !!s.text.trim(),
    );
  function update(row: SnapshotRow) {
    setPage((old) =>
      old
        ? { ...old, items: [row, ...old.items.filter((v) => v.id !== row.id)] }
        : old,
    );
  }
  function load(more = false) {
    void task.run(
      (signal) =>
        api.snapshots(context, more ? page?.next_cursor || "" : "", signal),
      (next) => {
        setPage((old) =>
          more && old
            ? {
                ...next,
                items: [
                  ...old.items,
                  ...next.items.filter(
                    (v) => !old.items.some((p) => p.id === v.id),
                  ),
                ],
              }
            : next,
        );
      },
    );
  }
  function create() {
    if (!onCreate || !transcript?.source || !ready || disabled) return;
    const input = {
      label,
      result_sha256: transcript.source.result_sha256,
      structure_revision: transcript.structure_revision || 0,
      segment_revisions: Object.fromEntries(
        transcript.segments.map((s) => [s.id, s.revision]),
      ),
    };
    void task.run(
      () => onCreate({ ...input, request_id: task.id(input) }),
      update,
      true,
    );
  }
  return (
    <details
      className="snapshot-panel"
      onToggle={(e) => {
        if (!e.currentTarget.open) task.cancelRead();
      }}
    >
      <summary>검토본 보존</summary>
      <p className="muted">
        저장된 검토 완료본과 이력을 고정합니다. 이후 편집과 별도로 보관됩니다.
      </p>
      <button
        className="button secondary"
        disabled={task.busy}
        onClick={() => load()}
      >
        보존본 불러오기
      </button>
      {task.error && (
        <p role="alert" className="error">
          {task.error}
        </p>
      )}
      {task.busy && <p role="status">보존본 처리 중…</p>}
      {page?.can_create && onCreate && (
        <div className="snapshot-create">
          <label>
            보존본 이름
            <input
              maxLength={80}
              value={label}
              disabled={task.busy}
              onChange={(e) => setLabel(e.target.value)}
            />
          </label>
          <button
            className="button"
            disabled={task.busy || disabled || !ready}
            onClick={create}
          >
            검토 완료본 보존
          </button>
          {(!ready || disabled) && (
            <p className="muted">
              모든 발화를 검토 완료하고 초안을 저장하세요.
            </p>
          )}
        </div>
      )}
      {page && page.items.length === 0 && <p>보존본이 없습니다.</p>}
      <ul className="snapshot-list">
        {page?.items.map((row) => (
          <li key={row.id}>
            <span>
              {row.label || "검토본"} ·{" "}
              {new Date(row.captured_at).toLocaleString()} ·{" "}
              {row.state === "READY"
                ? "완료"
                : row.state === "PREPARING"
                  ? "준비 중"
                  : "취소"}
            </span>
            {row.state === "READY" && (
              <button
                className="button secondary"
                disabled={task.busy}
                onClick={() =>
                  void task.run(
                    (signal) => api.snapshot(context, row.id, signal),
                    (result) => {
                      setView(result);
                      setHistory(null);
                      setVisible(200);
                      if (downloadUrl.current)
                        URL.revokeObjectURL(downloadUrl.current);
                      downloadUrl.current = null;
                      setDownload(null);
                    },
                  )
                }
              >
                보존본 보기
              </button>
            )}
            {row.can_resume && (
              <>
                <button
                  className="button secondary"
                  disabled={task.busy}
                  onClick={() =>
                    void task.run(
                      () => api.resumeSnapshot(context, row.id),
                      update,
                      true,
                    )
                  }
                >
                  보존 준비 재개
                </button>
                <button
                  className="button secondary"
                  disabled={task.busy}
                  onClick={() =>
                    void task.run(
                      () => api.cancelSnapshot(context, row.id, row.revision),
                      update,
                      true,
                    )
                  }
                >
                  보존 준비 취소
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      {page?.next_cursor && (
        <button
          className="button secondary"
          disabled={task.busy}
          onClick={() => load(true)}
        >
          보존본 더 보기
        </button>
      )}
      {view && (
        <section aria-label="보존된 검토본" className="snapshot-view">
          <h3>{view.manifest.label || "검토본"} · 읽기 전용</h3>
          <p className="muted">
            {view.manifest.segment_count}개 발화 · 이력{" "}
            {view.manifest.history_count}개 · 원문 ASR 참조 포함
          </p>
          <div className="button-row">
            {(["txt", "csv", "json", "zip"] as const).map((format) => (
              <button
                className="button secondary"
                key={format}
                disabled={task.busy}
                onClick={() =>
                  void task.run(
                    (signal) =>
                      api.downloadSnapshot(
                        context,
                        view.manifest.id,
                        format,
                        signal,
                      ),
                    (result) => {
                      if (downloadUrl.current)
                        URL.revokeObjectURL(downloadUrl.current);
                      downloadUrl.current = result?.url || null;
                      setDownload(result || null);
                    },
                  )
                }
              >
                {format === "zip" ? "전사문·이력 ZIP" : format.toUpperCase()}
              </button>
            ))}
          </div>
          {download && (
            <a href={download.url} download={download.filename}>
              다운로드 파일 다시 열기
            </a>
          )}
          <ol>
            {view.transcript.segments.slice(0, visible).map((s) => (
              <li key={s.id}>
                <strong>{s.speaker}</strong> <span>{s.text}</span>
              </li>
            ))}
          </ol>
          {visible < view.transcript.segments.length && (
            <button
              className="button secondary"
              onClick={() => setVisible((v) => v + 200)}
            >
              발화 더 보기
            </button>
          )}
          <button
            className="button secondary"
            disabled={task.busy}
            onClick={() =>
              void task.run(
                (signal) =>
                  api.snapshotHistory(context, view.manifest.id, 0, signal),
                setHistory,
              )
            }
          >
            보존 이력 보기
          </button>
          {history && (
            <div aria-label="보존된 수정 이력">
              <p>전체 {history.total}개</p>
              <ol>
                {history.items.map((e) => (
                  <li key={e.id}>
                    {e.editor_name} · {e.operation || "발화 수정"} ·{" "}
                    {new Date(e.created_at).toLocaleString()}
                  </li>
                ))}
              </ol>
              {history.next_offset !== null && (
                <button
                  className="button secondary"
                  disabled={task.busy}
                  onClick={() =>
                    void task.run(
                      (signal) =>
                        api.snapshotHistory(
                          context,
                          view.manifest.id,
                          history.next_offset!,
                          signal,
                        ),
                      (next) =>
                        setHistory({
                          ...next,
                          items: [...history.items, ...next.items],
                        }),
                    )
                  }
                >
                  보존 이력 더 보기
                </button>
              )}
            </div>
          )}
          <details>
            <summary>보존본 식별·무결성</summary>
            <p>{view.manifest.id}</p>
            <p className="snapshot-hash">
              전사문 SHA-256 {view.manifest.transcript_sha256}
            </p>
            <p className="snapshot-hash">
              이력 SHA-256 {view.manifest.history_sha256}
            </p>
          </details>
        </section>
      )}
    </details>
  );
}
