import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { ReviewContext, Transcript } from "../types";
import type { ScienceMatches } from "../types/science-terms";

export default function ScienceTermsPanel({
  context,
  transcript,
  disabled,
  onNavigate,
  onPlay,
}: {
  context: ReviewContext;
  transcript: Transcript;
  disabled: boolean;
  onNavigate: (id: string) => void;
  onPlay: (range: { start_ms: number; end_ms: number }) => void;
}) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<ScienceMatches | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (disabled) {
      controller.current?.abort();
      setBusy(false);
      setResult(null);
    }
  }, [disabled]);
  async function load(offset = 0) {
    if (disabled || busy) return;
    const request = new AbortController();
    controller.current?.abort();
    controller.current = request;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const data = await api.matchScienceTerms(
        context,
        { query, offset, limit: 20 },
        request.signal,
      );
      if (request.signal.aborted) return;
      const revisions = Object.fromEntries(
        transcript.segments.map((s) => [s.id, s.revision]),
      );
      if (
        data.project_id !== context.project_id ||
        data.job_id !== context.job_id ||
        data.run_id !== context.run_id ||
        data.source_sha256 !== transcript.source?.source_sha256 ||
        data.result_sha256 !== transcript.source?.result_sha256 ||
        data.structure_revision !== (transcript.structure_revision || 0) ||
        Object.keys(data.segment_revisions).length !==
          Object.keys(revisions).length ||
        Object.keys(revisions).some(
          (id) => data.segment_revisions[id] !== revisions[id],
        ) ||
        data.offset !== offset ||
        data.query !== query ||
        data.scope !== "active_server_saved" ||
        !data.complete_counts
      )
        throw new Error(
          "저장본이 바뀌었습니다. 새로고침 후 용어를 확인하세요.",
        );
      setResult(data);
    } catch (e) {
      if (!request.signal.aborted)
        setError(
          e instanceof Error ? e.message : "과학 용어를 확인하지 못했습니다.",
        );
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }
  return (
    <details className="settings-card science-terms">
      <summary>과학 용어 확인</summary>
      <p className="muted">
        관리자가 등록한 출처 자료와 저장된 원문·수정본의 표기를 확인합니다.
        용어가 나왔다는 이유로 오류로 판단하거나 전사문을 바꾸지 않습니다.
      </p>
      <label className="field">
        과학 용어·영역·교육과정 코드 검색
        <input
          maxLength={80}
          disabled={disabled || busy}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setResult(null);
          }}
        />
      </label>
      <button
        type="button"
        className="button secondary"
        disabled={disabled || busy}
        onClick={() => void load()}
      >
        {busy ? "과학 용어 확인 중…" : "저장본의 과학 용어 확인"}
      </button>
      {disabled && (
        <p role="status">편집 내용을 저장한 뒤 용어를 확인하세요.</p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {result && !disabled && (
        <>
          {result.catalog.source ? (
            <p>
              자료 v{result.catalog.revision} · {result.catalog.source.title} (
              {result.catalog.source.version})
              {result.catalog.source.url && (
                <>
                  {" "}
                  ·{" "}
                  <a
                    href={result.catalog.source.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    출처 보기
                  </a>
                </>
              )}
            </p>
          ) : (
            <p>
              등록된 용어 자료가 없습니다. 공식 교육과정 자료는 아직 연결되지
              않았습니다.
            </p>
          )}
          <p role="status">
            일치 {result.matched_terms.length}용어 · 발화별 결과 {result.total}
            개
          </p>
          <p className="muted">
            원문/수정본의 대소문자 구분·정확한 표기 기준입니다. 단어 경계나
            개념의 정확성은 판정하지 않습니다. 대표 표기와 관련 용어를 자동 교정
            규칙으로 사용하지 않습니다.
          </p>
          {result.items.map((item) => {
            const segment = transcript.segments.find(
              (s) => s.id === item.segment_id,
            );
            if (!segment) return null;
            let previous = 0;
            const pieces = item.spans.map((s, i) => {
              const before = segment.text.slice(previous, s.start);
              previous = s.end;
              return (
                <span key={i}>
                  {before}
                  <mark>{segment.text.slice(s.start, s.end)}</mark>
                </span>
              );
            });
            return (
              <article
                className="structure-preview"
                key={`${item.segment_id}:${item.entry.term}`}
              >
                <p>
                  <strong>{item.entry.term}</strong> · {item.entry.subjectArea}{" "}
                  {item.entry.curriculumCode} · {segment.speaker}
                  {item.manually_added ? " · 직접 추가" : ""}
                </p>
                <p>
                  수정본 {item.saved_occurrences}회 · 원문{" "}
                  {item.original_occurrences}회
                  {item.spans_limited ? " · 강조는 처음 5곳" : ""}
                </p>
                <p className="concordance">
                  {pieces}
                  {segment.text.slice(previous)}
                </p>
                {item.saved_occurrences === 0 && (
                  <p className="muted">
                    원문에만 있는 표기입니다. 누락이나 오인식을 확정한 결과가
                    아닙니다.
                  </p>
                )}
                <div className="coverage-actions">
                  <button
                    type="button"
                    className="button secondary"
                    onClick={() => onNavigate(segment.id)}
                  >
                    용어 발화 보기
                  </button>
                  <button
                    type="button"
                    className="button secondary"
                    disabled={
                      segment.start_ms === null ||
                      segment.end_ms === null ||
                      segment.end_ms <= segment.start_ms
                    }
                    onClick={() =>
                      onPlay({
                        start_ms: segment.start_ms!,
                        end_ms: segment.end_ms!,
                      })
                    }
                  >
                    용어 구간 듣기
                  </button>
                </div>
              </article>
            );
          })}
          {result.catalog.term_count > 0 && !result.items.length && (
            <p>해당하는 저장 발화가 없습니다.</p>
          )}
          <div className="coverage-actions">
            {result.offset > 0 && (
              <button
                type="button"
                className="button secondary"
                disabled={busy}
                onClick={() => void load(Math.max(0, result.offset - 20))}
              >
                이전 용어 결과
              </button>
            )}
            {result.next_offset !== null && (
              <button
                type="button"
                className="button secondary"
                disabled={busy}
                onClick={() => void load(result.next_offset!)}
              >
                다음 용어 결과
              </button>
            )}
          </div>
        </>
      )}
    </details>
  );
}
