import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type {
  DuplicateDecision,
  DuplicateReport,
  DuplicateRestoration,
  ReviewContext,
  Transcript,
} from "../types";

export default function DuplicateReviewPanel({
  context,
  transcript,
  disabled,
  onResolve,
  onRestore,
  onPlay,
}: {
  context: ReviewContext;
  transcript: Transcript;
  disabled: boolean;
  onResolve?: (data: DuplicateDecision) => Promise<void>;
  onRestore?: (data: DuplicateRestoration) => Promise<void>;
  onPlay: (range: { start_ms: number; end_ms: number }) => void;
}) {
  const [result, setResult] = useState<DuplicateReport | null>(null);
  const [selected, setSelected] = useState("");
  const [side, setSide] = useState<"left" | "right">("right");
  const [confirmed, setConfirmed] = useState(false);
  const [limit, setLimit] = useState(10);
  const [excludedLimit, setExcludedLimit] = useState(10);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const lock = useRef(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      request.current?.abort();
    };
  }, []);
  useEffect(() => {
    if (disabled && !lock.current) {
      request.current?.abort();
      setResult(null);
      setConfirmed(false);
      if (!lock.current) setBusy(false);
    }
  }, [disabled]);
  const locked = disabled || busy;
  const chosen = result?.items.find((item) => item.candidate_id === selected);
  const remaining =
    chosen?.[side === "left" ? "left_after_text" : "right_after_text"] || "";
  async function load() {
    if (locked || lock.current) return;
    const controller = new AbortController();
    request.current?.abort();
    request.current = controller;
    setBusy(true);
    setResult(null);
    setSelected("");
    setConfirmed(false);
    setError("");
    try {
      const data = await api.duplicateCandidates(context, controller.signal);
      if (controller.signal.aborted || !alive.current) return;
      const revisions = Object.fromEntries(
        transcript.segments.map((s) => [s.id, s.revision]),
      );
      if (
        data.algorithm_version !== 2 ||
        data.automatically_removed !== false ||
        data.structure_revision !== (transcript.structure_revision || 0) ||
        Object.keys(data.segment_revisions).length !==
          Object.keys(revisions).length ||
        Object.entries(revisions).some(
          ([id, rev]) => data.segment_revisions[id] !== rev,
        ) ||
        data.source_sha256 !== transcript.source?.source_sha256 ||
        data.result_sha256 !== transcript.source?.result_sha256
      )
        throw new Error(
          "저장본이 바뀌었습니다. 저장본 새로고침 후 후보를 불러오세요.",
        );
      setResult(data);
      setLimit(10);
      setExcludedLimit(10);
    } catch (e) {
      if (!controller.signal.aborted && alive.current)
        setError(e instanceof Error ? e.message : "후보 조회 실패");
    } finally {
      if (!controller.signal.aborted && alive.current) setBusy(false);
    }
  }
  async function save(action: () => Promise<void>) {
    if (locked || lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await action();
      if (alive.current) {
        setResult(null);
        setSelected("");
        setConfirmed(false);
      }
    } catch (e) {
      if (alive.current)
        setError(e instanceof Error ? e.message : "중복 검토 저장 실패");
    } finally {
      lock.current = false;
      if (alive.current) setBusy(false);
    }
  }
  return (
    <details
      className="settings-card duplicate-review"
      onToggle={(e) => {
        if (!e.currentTarget.open && !lock.current) {
          request.current?.abort();
          setResult(null);
          setConfirmed(false);
          setBusy(false);
        }
      }}
    >
      <summary>경계 중복 검토</summary>
      <button
        type="button"
        className="button secondary"
        disabled={locked}
        onClick={() => void load()}
      >
        중복 후보 불러오기
      </button>
      {busy && <p role="status">처리 중…</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {result && (
        <>
          <p>
            후보 {result.items.length}개 · 원문과 반복 발화를 듣고 판단하세요.
          </p>
          {!result.items.length && <p>찾은 경계 중복 후보가 없습니다.</p>}
          {result.scan?.limited && (
            <p>분석 한도나 원본 형식으로 일부 범위는 비교하지 못했습니다.</p>
          )}
          {result.candidate_limit_reached && (
            <p>후보 {result.candidate_limit}개 상한에 도달했습니다.</p>
          )}
          <div aria-label="중복 후보 목록">
            {result.items.slice(0, limit).map((item, index) => (
              <button
                type="button"
                className="button secondary"
                key={item.candidate_id}
                disabled={locked}
                aria-pressed={selected === item.candidate_id}
                onClick={() => {
                  setSelected(item.candidate_id);
                  setSide("right");
                  setConfirmed(false);
                  setError("");
                }}
              >
                후보 {index + 1} · {item.matched_text.slice(0, 60)}
              </button>
            ))}
          </div>
          {result.items.length > limit && (
            <button
              type="button"
              className="button secondary"
              disabled={locked}
              onClick={() => setLimit((n) => n + 10)}
            >
              후보 더 보기
            </button>
          )}
          {chosen && (
            <section aria-label="중복 검토 미리보기">
              {(["left", "right"] as const).map((part) => {
                const s = chosen[part];
                return (
                  <div key={part}>
                    <strong>
                      {part === "left" ? "앞 조각" : "뒤 조각"} · {s.speaker}
                    </strong>
                    <pre>{s.text}</pre>
                    {s.start_ms !== null && s.end_ms !== null && (
                      <button
                        type="button"
                        className="button secondary"
                        disabled={locked}
                        onClick={() =>
                          onPlay({ start_ms: s.start_ms!, end_ms: s.end_ms! })
                        }
                      >
                        {part === "left" ? "앞 발화 듣기" : "뒤 발화 듣기"}
                      </button>
                    )}
                  </div>
                );
              })}
              <p>겹친 표기</p>
              <pre>{chosen.matched_text}</pre>
              <button
                type="button"
                className="button secondary"
                disabled={locked}
                onClick={() =>
                  onPlay({
                    start_ms: Math.max(0, chosen.start_ms - 1000),
                    end_ms: Math.min(
                      Math.floor(
                        (transcript.audio?.duration_seconds ||
                          chosen.end_ms / 1000) * 1000,
                      ),
                      chosen.end_ms + 1000,
                    ),
                  })
                }
              >
                경계 함께 듣기
              </button>
              {!chosen.can_resolve && (
                <p role="status">{chosen.blocked_reason}</p>
              )}
              {onResolve && (
                <>
                  <label className="field">
                    중복을 뺄 쪽
                    <select
                      value={side}
                      disabled={locked || !chosen.can_resolve}
                      onChange={(e) => {
                        setSide(e.target.value as typeof side);
                        setConfirmed(false);
                      }}
                    >
                      <option value="right">뒤 조각에서 제외</option>
                      <option value="left">앞 조각에서 제외</option>
                    </select>
                  </label>
                  <p>
                    {remaining.trim()
                      ? "저장 후 남는 발화"
                      : "선택한 발화를 검토본에서 제외합니다."}
                  </p>
                  {remaining.trim() && (
                    <pre aria-label="제외 후 발화">{remaining}</pre>
                  )}
                  <label>
                    <input
                      type="checkbox"
                      checked={confirmed}
                      disabled={locked || !chosen.can_resolve}
                      onChange={(e) => setConfirmed(e.target.checked)}
                    />
                    음성을 듣고 중복으로 판단했습니다.
                  </label>
                  <button
                    type="button"
                    className="button primary"
                    disabled={locked || !chosen.can_resolve || !confirmed}
                    onClick={() => {
                      if (!result || !confirmed || !chosen.can_resolve) return;
                      void save(() =>
                        onResolve({
                          structure_revision: result.structure_revision,
                          result_sha256: result.result_sha256,
                          candidate_id: chosen.candidate_id,
                          remove_from: side,
                          left_revision: chosen.left.revision,
                          right_revision: chosen.right.revision,
                        }),
                      );
                    }}
                  >
                    선택한 중복 제외 저장
                  </button>
                </>
              )}
            </section>
          )}
          <details>
            <summary>제외한 중복 {result.excluded.length}개</summary>
            {result.excluded.slice(0, excludedLimit).map((item) => (
              <article key={item.segment.id}>
                <strong>
                  {item.segment.speaker} · {item.excluded_by}
                </strong>
                <pre>{item.segment.text}</pre>
                {!!item.replacement_segments.length && (
                  <>
                    <p>현재 남은 발화</p>
                    {item.replacement_segments.map((s) => (
                      <pre key={s.id}>{s.text}</pre>
                    ))}
                  </>
                )}
                {item.segment.start_ms !== null &&
                  item.segment.end_ms !== null && (
                    <button
                      type="button"
                      className="button secondary"
                      disabled={locked}
                      onClick={() =>
                        onPlay({
                          start_ms: item.segment.start_ms!,
                          end_ms: item.segment.end_ms!,
                        })
                      }
                    >
                      제외 전 발화 듣기
                    </button>
                  )}
                {item.blocked_reason && (
                  <p role="status">{item.blocked_reason}</p>
                )}
                {onRestore && (
                  <button
                    type="button"
                    className="button secondary"
                    disabled={locked || !item.can_restore}
                    onClick={() => {
                      if (!result || !item.can_restore) return;
                      void save(() =>
                        onRestore({
                          structure_revision: result.structure_revision,
                          result_sha256: result.result_sha256,
                          segment_id: item.segment.id,
                          revision: item.segment.revision,
                          exclusion_event_id: item.exclusion_event_id,
                          segment_revisions: result.segment_revisions,
                        }),
                      );
                    }}
                  >
                    이 중복 처리 복원
                  </button>
                )}
              </article>
            ))}
            {result.excluded.length > excludedLimit && (
              <button
                type="button"
                className="button secondary"
                disabled={locked}
                onClick={() => setExcludedLimit((n) => n + 10)}
              >
                제외 목록 더 보기
              </button>
            )}
          </details>
        </>
      )}
    </details>
  );
}
