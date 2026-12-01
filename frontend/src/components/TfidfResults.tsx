import { useState } from "react";
import type { TfidfAnalysis } from "../types/term-statistics";

export default function TfidfResults({
  analysis,
  onTerm,
}: {
  analysis: TfidfAnalysis;
  onTerm?: (term: { term: string; pos: string }) => void;
}) {
  const [document, setDocument] = useState("");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(50);
  const selected = analysis.documents.find((d) => d.id === document);
  const rows = (selected?.terms ?? analysis.terms).filter((t) =>
    `${t.term} ${t.pos}`
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );
  const unit =
    analysis.document_unit === "utterance" ? "검토 완료 발화" : "저장된 화자";
  return (
    <details className="tfidf-results">
      <summary>TF-IDF 핵심 용어</summary>
      <p>
        문서 단위: {unit} · 전체 {analysis.document_count}문서 · 용어 없는 문서{" "}
        {analysis.document_count - analysis.nonempty_document_count}개
      </p>
      {analysis.document_count === 0 && (
        <p>분석할 검토 완료 문서가 없습니다.</p>
      )}
      {analysis.document_count === 1 && (
        <p role="status">
          문서가 1개라 문서 간 특이성을 비교할 수 없습니다. IDF는 모두 1이며
          빈도에 따른 순위입니다.
        </p>
      )}
      {analysis.document_count > 0 && (
        <>
          <label className="field">
            핵심 용어 범위
            <select
              value={document}
              onChange={(e) => {
                setDocument(e.target.value);
                setLimit(50);
              }}
            >
              <option value="">전체 평균</option>
              {analysis.documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            핵심 용어 검색
            <input
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setLimit(50);
              }}
            />
          </label>
          <p className="muted">
            {selected
              ? `선택 문서의 포함 형태소 ${selected.included_tokens}개. 문서 점수는 L2 정규화 값입니다.`
              : "전체 점수는 용어가 없는 문서도 포함한 문서별 L2 점수의 평균입니다."}{" "}
            IDF는 전체 {analysis.document_count}문서 기준입니다.
          </p>
          <div className="term-table-wrap">
            <table className="term-table">
              <caption>
                {selected?.label ?? "전체 평균"} TF-IDF · {rows.length}항목
              </caption>
              <thead>
                <tr>
                  <th scope="col">용어</th>
                  <th scope="col">품사</th>
                  <th scope="col">TF-IDF 점수</th>
                  <th scope="col">횟수</th>
                  <th scope="col">출현 문서 수</th>
                  <th scope="col">IDF</th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, limit).map((row) => (
                  <tr key={`${row.term}:${row.pos}`}>
                    <th scope="row">
                      {onTerm ? (
                        <button
                          type="button"
                          className="button text-button"
                          onClick={() => onTerm(row)}
                        >
                          {row.term}
                        </button>
                      ) : (
                        row.term
                      )}
                    </th>
                    <td>{row.pos}</td>
                    <td>{row.score.toFixed(8)}</td>
                    <td>{row.count}</td>
                    <td>
                      {row.document_frequency} / {analysis.document_count}
                    </td>
                    <td>{row.idf.toFixed(8)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length === 0 && <p>TF-IDF로 표시할 용어가 없습니다.</p>}
          {rows.length > limit && (
            <button
              type="button"
              className="button secondary"
              onClick={() => setLimit((n) => n + 50)}
            >
              핵심 용어 더 보기
            </button>
          )}
        </>
      )}
      <details>
        <summary>TF-IDF 계산 기준</summary>
        <p>
          TF = 문서 내 횟수, IDF = ln((1+N)/(1+df))+1. TF×IDF를 문서별 L2
          정규화합니다. 같은 기본형도 품사가 다르면 별도 용어입니다.
        </p>
        <p>
          현재 저장본 안의 상대 점수이며 과학적 중요도·정답·확률 점수가
          아닙니다. 발화 분할이나 화자 표기, 분석 단위를 바꾸면 점수도
          달라집니다.
        </p>
      </details>
    </details>
  );
}
