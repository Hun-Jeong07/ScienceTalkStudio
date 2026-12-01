import { useState } from "react";
import type { Transcript } from "../types";
import type { TermStatistics } from "../types/term-statistics";
import {
  researchTermKey as key,
  similarUtterances,
} from "../services/research";

type Term = { term: string; pos: string };
export default function ResearchExplorer({
  result,
  transcript,
  focus,
  onNavigate,
  onPlay,
}: {
  result: TermStatistics;
  transcript: Transcript;
  focus: Term | null;
  onNavigate?: (id: string) => void;
  onPlay?: (range: { start_ms: number; end_ms: number }) => void;
}) {
  const [view, setView] = useState("context");
  const [termKey, setTermKey] = useState(
    focus ? key(focus) : result.terms[0] ? key(result.terms[0]) : "",
  );
  const [pair, setPair] = useState<Term | null>(null);
  const [speaker, setSpeaker] = useState("");
  const [seed, setSeed] = useState(result.similarity.documents[0]?.id || "");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(20);
  const [topic, setTopic] = useState(0);
  const byId = new Map(transcript.segments.map((s) => [s.id, s]));
  const eligible = result.evidence.filter((entry) => {
    const segment = byId.get(entry.segment_id);
    return (
      segment &&
      (!speaker || segment.speaker === speaker) &&
      (!pair ||
        [...entry.spans, ...(entry.unlocated || [])].some(
          (s) => key(s) === key(pair),
        ))
    );
  });
  const unlocated = eligible.reduce(
    (sum, entry) =>
      sum +
      (entry.unlocated || [])
        .filter((t) => key(t) === termKey)
        .reduce((n, t) => n + t.count, 0),
    0,
  );
  const hits = eligible.flatMap((entry) => {
    const segment = byId.get(entry.segment_id)!;
    return entry.spans
      .filter((s) => key(s) === termKey)
      .map((span) => ({ span, segment }));
  });
  const related = similarUtterances(result.similarity.documents, seed);
  const pairs = result.cooccurrence.pairs.filter((p) =>
    `${p.left.term} ${p.right.term} ${p.left.pos} ${p.right.pos}`
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );
  function actions(id: string) {
    const s = byId.get(id);
    if (!s) return null;
    return (
      <span className="coverage-actions">
        {onNavigate && (
          <button
            type="button"
            className="button secondary"
            onClick={() => onNavigate(id)}
          >
            발화 보기
          </button>
        )}
        {onPlay && (
          <button
            type="button"
            className="button secondary"
            disabled={
              s.start_ms === null || s.end_ms === null || s.end_ms <= s.start_ms
            }
            onClick={() => onPlay({ start_ms: s.start_ms!, end_ms: s.end_ms! })}
          >
            구간 듣기
          </button>
        )}
      </span>
    );
  }
  function chooseTerm(term: Term) {
    setTermKey(key(term));
    setPair(null);
    setView("context");
    setLimit(20);
  }
  return (
    <details open={Boolean(focus)} className="research-explorer">
      <summary>문맥·유사 발화·동시출현·토픽</summary>
      <label className="field">
        연구 분석 보기
        <select
          value={view}
          onChange={(e) => {
            setView(e.target.value);
            setLimit(20);
          }}
        >
          <option value="context">용어 문맥</option>
          <option value="similar">유사 발화</option>
          <option value="cooccurrence">함께 나온 용어</option>
          <option value="topics">LDA 토픽</option>
        </select>
      </label>
      {view === "context" && (
        <>
          <label className="field">
            문맥 용어
            <select
              value={termKey}
              onChange={(e) => {
                setTermKey(e.target.value);
                setPair(null);
                setLimit(20);
              }}
            >
              <option value="">용어 선택</option>
              {result.terms.map((t) => (
                <option key={key(t)} value={key(t)}>
                  {t.term} · {t.pos}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            문맥 화자
            <select
              value={speaker}
              onChange={(e) => {
                setSpeaker(e.target.value);
                setLimit(20);
              }}
            >
              <option value="">전체 화자</option>
              {result.speakers.map((s) => (
                <option key={s.speaker} value={s.speaker}>
                  {s.speaker}
                </option>
              ))}
            </select>
          </label>
          {pair && (
            <p>
              함께 나온 용어: {pair.term} · {pair.pos}{" "}
              <button
                type="button"
                className="button text-button"
                onClick={() => setPair(null)}
              >
                조건 해제
              </button>
            </p>
          )}
          <p role="status">
            문맥 {hits.length}회 · {new Set(hits.map((h) => h.segment.id)).size}
            발화
          </p>
          {unlocated > 0 && (
            <p className="muted">
              표기 위치 없는 분석 형태소 {unlocated}회는 빈도에 포함되지만 원문
              강조에서는 제외합니다.
            </p>
          )}
          {hits.slice(0, limit).map(({ span, segment }, i) => (
            <article
              key={`${segment.id}:${span.start}:${span.end}:${i}`}
              className="structure-preview"
            >
              <p>{segment.speaker}</p>
              <p className="concordance">
                {Array.from(segment.text.slice(0, span.start))
                  .slice(-35)
                  .join("")}
                <mark>{segment.text.slice(span.start, span.end)}</mark>
                {Array.from(segment.text.slice(span.end)).slice(0, 35).join("")}
              </p>
              <details>
                <summary>전체 발화</summary>
                <pre>{segment.text}</pre>
              </details>
              {actions(segment.id)}
            </article>
          ))}
          {hits.length === 0 && <p>해당하는 검토 완료 발화가 없습니다.</p>}
          {hits.length > limit && (
            <button
              type="button"
              className="button secondary"
              onClick={() => setLimit((n) => n + 20)}
            >
              문맥 더 보기
            </button>
          )}
        </>
      )}
      {view === "similar" && (
        <>
          <label className="field">
            기준 발화
            <select
              value={seed}
              onChange={(e) => {
                setSeed(e.target.value);
                setLimit(20);
              }}
            >
              <option value="">발화 선택</option>
              {result.similarity.documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>
          {seed && actions(seed)}
          <p className="muted">
            검토 완료 발화의 TF-IDF 코사인 유사도입니다. 공통 기본형·품사에 따른
            점수이며 문장 의미나 정답 유사도가 아닙니다.
          </p>
          {related.slice(0, limit).map((d) => (
            <article key={d.id} className="structure-preview">
              <p>
                유사도 {d.score.toFixed(6)} · {byId.get(d.id)?.speaker}
              </p>
              <p className="concordance">{byId.get(d.id)?.text}</p>
              {actions(d.id)}
            </article>
          ))}
          {related.length === 0 && (
            <p>공유 용어가 있는 다른 발화가 없습니다.</p>
          )}
          {related.length > limit && (
            <button
              type="button"
              className="button secondary"
              onClick={() => setLimit((n) => n + 20)}
            >
              유사 발화 더 보기
            </button>
          )}
        </>
      )}
      {view === "cooccurrence" && (
        <>
          <p>
            같은 검토 완료 발화에 함께 나온 횟수입니다. 발화 안의 반복은 한
            번으로 셉니다.
          </p>
          <p className="muted">
            빈도 상위 {result.cooccurrence.selected_vocabulary} /{" "}
            {result.cooccurrence.eligible_vocabulary}용어 기준
            {result.cooccurrence.vocabulary_limited
              ? ` · 상위 ${result.cooccurrence.vocabulary_limit}개로 제한됨`
              : ""}
            . Jaccard = 동시출현 발화 수 ÷ 두 용어 중 하나라도 나온 발화 수.
          </p>
          <label className="field">
            동시출현 용어 검색
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setLimit(20);
              }}
            />
          </label>
          <div className="term-table-wrap">
            <table className="term-table">
              <caption>동시출현 {pairs.length}쌍</caption>
              <thead>
                <tr>
                  <th>용어 쌍</th>
                  <th>발화 수</th>
                  <th>Jaccard</th>
                </tr>
              </thead>
              <tbody>
                {pairs.slice(0, limit).map((p) => (
                  <tr key={`${key(p.left)}:${key(p.right)}`}>
                    <td>
                      <button
                        type="button"
                        className="button text-button"
                        onClick={() => {
                          chooseTerm(p.left);
                          setPair(p.right);
                        }}
                      >
                        {p.left.term} ({p.left.pos}) · {p.right.term} (
                        {p.right.pos}) 문맥
                      </button>
                    </td>
                    <td>{p.count}</td>
                    <td>{p.jaccard.toFixed(6)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!pairs.length && <p>조건에 맞는 동시출현 쌍이 없습니다.</p>}
          {pairs.length > limit && (
            <button
              type="button"
              className="button secondary"
              onClick={() => setLimit((n) => n + 20)}
            >
              동시출현 더 보기
            </button>
          )}
        </>
      )}
      {view === "topics" && (
        <>
          {result.topic_model.status !== "ready" ? (
            <p role="status">
              {result.topic_model.reason} 분석 설정의 ‘LDA 토픽 수’를 선택하고
              다시 분석하세요.
            </p>
          ) : (
            <>
              <p>
                로컬 LDA · {result.topic_model.document_count}문서 ·{" "}
                {result.topic_model.vocabulary_size}용어 · scikit-learn{" "}
                {result.topic_model.library_version}
              </p>
              <p className="muted">
                탐색용 자동 묶음입니다. 과학 개념·정답 분류가 아니며 토픽 번호는
                이번 분석 안에서만 유효합니다. 상위 20용어의 비중은 전체 어휘를
                분모로 합니다.
              </p>
              <label className="field">
                탐색 토픽
                <select
                  value={topic}
                  onChange={(e) => {
                    setTopic(Number(e.target.value));
                    setLimit(20);
                  }}
                >
                  {result.topic_model.topics.map((t) => (
                    <option key={t.id} value={t.id}>
                      토픽 {t.id + 1} · 평균 비중 {(t.share * 100).toFixed(2)}%
                    </option>
                  ))}
                </select>
              </label>
              <ul>
                {result.topic_model.topics[topic]?.terms.map((t) => (
                  <li key={key(t)}>
                    <button
                      type="button"
                      className="button text-button"
                      onClick={() => chooseTerm(t)}
                    >
                      {t.term} · {t.pos}
                    </button>{" "}
                    {(t.weight * 100).toFixed(3)}%
                  </li>
                ))}
              </ul>
              {result.topic_model.documents
                .slice()
                .sort((a, b) => b.weights[topic] - a.weights[topic])
                .slice(0, limit)
                .map((d) => (
                  <article key={d.id} className="structure-preview">
                    <p>
                      {d.label} · 비중 {(d.weights[topic] * 100).toFixed(2)}%
                    </p>
                    {d.segment_ids.map((id) => (
                      <div key={id}>{actions(id)}</div>
                    ))}
                  </article>
                ))}
              {result.topic_model.documents.length > limit && (
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => setLimit((n) => n + 20)}
                >
                  토픽 문서 더 보기
                </button>
              )}
            </>
          )}
        </>
      )}
    </details>
  );
}
