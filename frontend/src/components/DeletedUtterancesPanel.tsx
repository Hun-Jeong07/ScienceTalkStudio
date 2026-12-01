import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type {
  DeletedUtterances,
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
  onPlay,
}: {
  context: ReviewContext;
  transcript: Transcript;
  disabled: boolean;
  onRestore?: (data: SelectedRestore) => Promise<void>;
  onPlay: (range: { start_ms: number; end_ms: number }) => void;
}) {
  const [result, setResult] = useState<DeletedUtterances | null>(null);
  const [selected, setSelected] = useState("");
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
          <div className="deleted-list" aria-label="삭제한 발화 목록">
            {visible.slice(0, limit).map((item) => (
              <button
                key={item.segment.id}
                type="button"
                className="button secondary deleted-row"
                aria-pressed={selected === item.segment.id}
                disabled={locked}
                onClick={() => {
                  setSelected(item.segment.id);
                  setError("");
                }}
              >
                <span>
                  {item.segment.speaker} · {stamp(item.segment.start_ms)}–
                  {stamp(item.segment.end_ms)}
                </span>
                <span>{item.segment.text}</span>
              </button>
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
                {onRestore && (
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
