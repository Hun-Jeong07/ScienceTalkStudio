import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type {
  DeletedUtterances,
  BatchRestore,
  ReviewContext,
  SelectedRestore,
  Transcript,
} from "../types";

const stamp = (ms: number | null) =>
  ms === null
    ? "시간 미상"
    : `${Math.floor(ms / 60000)}:${((ms / 1000) % 60).toFixed(1).padStart(4, "0")}`;

export default function DeletedUtterancesPanel({
  context,
  transcript,
  disabled,
  onRestore,
  onRestoreBatch,
  onPlay,
}: {
  context: ReviewContext;
  transcript: Transcript;
  disabled: boolean;
  onRestore?: (data: SelectedRestore) => Promise<void>;
  onRestoreBatch?: (data: BatchRestore) => Promise<void>;
  onPlay: (range: { start_ms: number; end_ms: number }) => void;
}) {
  const [result, setResult] = useState<DeletedUtterances | null>(null);
  const [selected, setSelected] = useState("");
  const [checked, setChecked] = useState<Set<string>>(() => new Set());
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(10);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function load() {
    if (disabled || saving || loading) return;
    const request = new AbortController();
    controller.current?.abort();
    controller.current = request;
    setLoading(true);
    setError("");
    setResult(null);
    setSelected("");
    setChecked(new Set());
    try {
      const data = await api.deletedSegments(context, request.signal);
      if (request.signal.aborted) return;
      const revisions = Object.fromEntries(
        transcript.segments.map((s) => [s.id, s.revision]),
      );
      if (
        data.structure_revision !== (transcript.structure_revision || 0) ||
        Object.keys(data.segment_revisions).length !==
          Object.keys(revisions).length ||
        Object.keys(revisions).some(
          (id) => data.segment_revisions[id] !== revisions[id],
        ) ||
        (transcript.source &&
          (data.source_sha256 !== transcript.source.source_sha256 ||
            data.result_sha256 !== transcript.source.result_sha256))
      )
        throw new Error(
          "저장본이 바뀌었습니다. 저장본 새로고침 후 목록을 불러오세요.",
        );
      setResult(data);
      setLimit(10);
    } catch (e) {
      if (!request.signal.aborted)
        setError(
          e instanceof Error ? e.message : "삭제 목록을 불러오지 못했습니다.",
        );
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }
  const chosen = result?.items.find((item) => item.segment.id === selected);
  const query = search.trim().toLocaleLowerCase();
  const visible =
    result?.items.filter((item) =>
      `${item.segment.speaker} ${item.segment.text}`
        .toLocaleLowerCase()
        .includes(query),
    ) || [];
  const locked = disabled || loading || saving;
  const selectedItems =
    result?.items.filter((item) => checked.has(item.segment.id)) || [];
  const hiddenCount = selectedItems.filter(
    (item) => !visible.some((v) => v.segment.id === item.segment.id),
  ).length;
  function toggle(id: string, value: boolean) {
    if (locked) return;
    if (value && checked.size >= 25) {
      setError("한 번에 최대 25개를 복원할 수 있습니다.");
      return;
    }
    setChecked((previous) => {
      const next = new Set(previous);
      if (value) next.add(id);
      else next.delete(id);
      return next;
    });
    setSelected(id);
    setError("");
  }
  async function restoreChecked() {
    if (
      !result ||
      locked ||
      !onRestoreBatch ||
      !selectedItems.length ||
      selectedItems.some((item) => !item.can_restore)
    )
      return;
    setSaving(true);
    setError("");
    try {
      const items = selectedItems.map((item) => ({
        segment_id: item.segment.id,
        revision: item.segment.revision,
        deletion_event_id: item.deletion_event_id,
      }));
      const common = {
        structure_revision: result.structure_revision,
        segment_revisions: result.segment_revisions,
      };
      if (items.length === 1 && onRestore)
        await onRestore({ ...common, ...items[0] });
      else await onRestoreBatch({ ...common, items });
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "선택 발화를 복원하지 못했습니다.",
      );
    } finally {
      setSaving(false);
    }
  }
  return (
    <details className="settings-card deleted-utterances">
      <summary>삭제한 발화</summary>
      <button
        type="button"
        className="button secondary"
        disabled={locked}
        onClick={() => void load()}
      >
        {loading
          ? "목록 불러오는 중…"
          : result
            ? "삭제 목록 새로고침"
            : "삭제 목록 불러오기"}
      </button>
      {result && (
        <>
          <p className="muted">삭제한 직접 추가 발화 {result.items.length}개</p>
          {result.items.length > 0 && (
            <label className="field">
              삭제 발화 검색
              <input
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setLimit(10);
                }}
              />
            </label>
          )}
          {result.items.length === 0 && <p>삭제한 발화가 없습니다.</p>}
          {result.items.length > 0 && visible.length === 0 && (
            <p>검색 결과가 없습니다.</p>
          )}
          {onRestoreBatch && result.items.length > 0 && (
            <>
              <div className="coverage-actions">
                <button
                  type="button"
                  className="button secondary"
                  disabled={locked}
                  onClick={() => {
                    const ids = new Set([
                      ...checked,
                      ...visible
                        .slice(0, limit)
                        .filter((item) => item.can_restore)
                        .map((item) => item.segment.id),
                    ]);
                    if (ids.size > 25) {
                      setError("한 번에 최대 25개를 복원할 수 있습니다.");
                      return;
                    }
                    setChecked(ids);
                    setError("");
                  }}
                >
                  표시된 항목 선택
                </button>
                <button
                  type="button"
                  className="button secondary"
                  disabled={locked || !checked.size}
                  onClick={() => {
                    setChecked(new Set());
                    setError("");
                  }}
                >
                  선택 해제
                </button>
                <span role="status">
                  {checked.size}개 선택
                  {hiddenCount ? ` · 검색 밖 ${hiddenCount}개` : ""}
                </span>
              </div>
              {selectedItems.length > 0 && (
                <>
                  <details>
                    <summary>복원할 {selectedItems.length}개 미리보기</summary>
                    <ul>
                      {selectedItems.map((item) => (
                        <li key={item.segment.id}>
                          {item.segment.speaker} ·{" "}
                          {stamp(item.segment.start_ms)}–
                          {stamp(item.segment.end_ms)} · {item.segment.text}
                        </li>
                      ))}
                    </ul>
                  </details>
                  <button
                    type="button"
                    className="button primary"
                    disabled={
                      locked || selectedItems.some((item) => !item.can_restore)
                    }
                    onClick={() => void restoreChecked()}
                  >
                    {saving
                      ? "복원 중…"
                      : selectedItems.length === 1
                        ? "선택 발화 복원"
                        : `선택 ${selectedItems.length}개 복원`}
                  </button>
                </>
              )}
            </>
          )}
          <div className="deleted-list" aria-label="삭제한 발화 목록">
            {visible.slice(0, limit).map((item) => (
              <div
                key={item.segment.id}
                className={onRestoreBatch ? "deleted-choice" : undefined}
              >
                {onRestoreBatch && (
                  <input
                    type="checkbox"
                    aria-label={`${item.segment.speaker} · ${item.segment.text} 복원 선택`}
                    checked={checked.has(item.segment.id)}
                    disabled={locked || !item.can_restore}
                    onChange={(e) => toggle(item.segment.id, e.target.checked)}
                  />
                )}
                <button
                  type="button"
                  className="button secondary deleted-row"
                  aria-pressed={selected === item.segment.id}
                  disabled={locked}
                  onClick={() => {
                    setSelected(item.segment.id);
                    setError("");
                    if (onRestoreBatch && !checked.size && item.can_restore)
                      setChecked(new Set([item.segment.id]));
                  }}
                >
                  <span>
                    {item.segment.speaker} · {stamp(item.segment.start_ms)}–
                    {stamp(item.segment.end_ms)}
                  </span>
                  <span>{item.segment.text}</span>
                </button>
              </div>
            ))}
          </div>
          {visible.length > limit && (
            <button
              type="button"
              className="button secondary"
              onClick={() => setLimit(limit + 10)}
            >
              삭제 발화 더 보기
            </button>
          )}
          {chosen && (
            <section
              aria-label="선택한 삭제 발화"
              className="structure-preview"
            >
              <p>
                {chosen.segment.speaker} · {stamp(chosen.segment.start_ms)}–
                {stamp(chosen.segment.end_ms)}
              </p>
              <pre>{chosen.segment.text}</pre>
              <p className="muted">
                {chosen.deleted_by} ·{" "}
                {new Date(chosen.deleted_at).toLocaleString("ko-KR")}
              </p>
              {chosen.blocked_reason && (
                <p role="status" className="error">
                  {chosen.blocked_reason}
                </p>
              )}
              <div className="coverage-actions">
                <button
                  type="button"
                  className="button secondary"
                  disabled={
                    locked ||
                    chosen.segment.start_ms === null ||
                    chosen.segment.end_ms === null
                  }
                  onClick={() =>
                    onPlay({
                      start_ms: chosen.segment.start_ms!,
                      end_ms: chosen.segment.end_ms!,
                    })
                  }
                >
                  삭제 발화 구간 듣기
                </button>
                {onRestore && !onRestoreBatch && (
                  <button
                    type="button"
                    className="button primary"
                    disabled={locked || !chosen.can_restore}
                    onClick={async () => {
                      if (locked || !chosen.can_restore || !result) return;
                      setSaving(true);
                      setError("");
                      try {
                        await onRestore({
                          structure_revision: result.structure_revision,
                          segment_revisions: result.segment_revisions,
                          segment_id: chosen.segment.id,
                          revision: chosen.segment.revision,
                          deletion_event_id: chosen.deletion_event_id,
                        });
                      } catch (e) {
                        setError(
                          e instanceof Error
                            ? e.message
                            : "발화를 복원하지 못했습니다.",
                        );
                      } finally {
                        setSaving(false);
                      }
                    }}
                  >
                    {saving ? "복원 중…" : "선택 발화 복원"}
                  </button>
                )}
              </div>
            </section>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </details>
  );
}
