import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import {
  termCSV,
  tfidfCSV,
  cooccurrenceCSV,
  topicsCSV,
} from "../services/term-export";
import TfidfResults from "./TfidfResults";
import ResearchExplorer from "./ResearchExplorer";
import type { ReviewContext, Transcript } from "../types";
import type { TermOptions, TermStatistics } from "../types/term-statistics";

export default function TermStatisticsPanel({
  context,
  transcript,
  disabled,
  onNavigate,
  onPlay,
}: {
  context: ReviewContext;
  transcript: Transcript;
  disabled: boolean;
  onNavigate?: (id: string) => void;
  onPlay?: (range: { start_ms: number; end_ms: number }) => void;
}) {
  const [profile, setProfile] = useState<TermOptions["profile"]>("nouns");
  const [numbers, setNumbers] = useState(false);
  const [tfidfUnit, setTfidfUnit] = useState<"utterance" | "speaker">(
    "utterance",
  );
  const [topicCount, setTopicCount] =
    useState<NonNullable<TermOptions["topic_count"]>>(0);
  const [focusTerm, setFocusTerm] = useState<{
    term: string;
    pos: string;
  } | null>(null);
  const [focusSerial, setFocusSerial] = useState(0);
  function focus(term: { term: string; pos: string }) {
    setFocusTerm(term);
    setFocusSerial((n) => n + 1);
  }
  const [stopwords, setStopwords] = useState("");
  const [result, setResult] = useState<TermStatistics | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [speaker, setSpeaker] = useState("");
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(50);
  const controller = useRef<AbortController | null>(null);
  const downloads = useRef<string[]>([]);
  useEffect(
    () => () => {
      controller.current?.abort();
      downloads.current.forEach((url) => URL.revokeObjectURL(url));
    },
    [],
  );
  useEffect(() => {
    if (disabled) {
      controller.current?.abort();
      setLoading(false);
      setResult(null);
    }
  }, [disabled]);
  async function analyze() {
    if (disabled || loading) return;
    const options: TermOptions = {
      profile,
      tfidf_unit: tfidfUnit,
      topic_count: topicCount,
      include_numbers: numbers,
      stopwords: [
        ...new Set(
          stopwords
            .split(/\r?\n/)
            .map((s) => s.trim())
            .filter(Boolean),
        ),
      ],
    };
    if (
      options.stopwords.length > 100 ||
      options.stopwords.some((s) => s.length > 60)
    ) {
      setError("제외어는 한 줄에 하나씩, 60자 이내 최대 100개입니다.");
      return;
    }
    const request = new AbortController();
    controller.current?.abort();
    controller.current = request;
    setLoading(true);
    setResult(null);
    setError("");
    try {
      const data = await api.termStatistics(context, options, request.signal);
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
          (id) => revisions[id] !== data.segment_revisions[id],
        ) ||
        data.scope !== "server_saved_reviewed_active" ||
        data.tfidf?.document_unit !== tfidfUnit ||
        data.topic_model?.requested_topics !== topicCount ||
        !data.complete
      )
        throw new Error(
          "저장본이 바뀌었습니다. 저장본 새로고침 후 다시 분석하세요.",
        );
      setResult(data);
      setFocusTerm(null);
      setSpeaker("");
      setSearch("");
      setLimit(50);
    } catch (e) {
      if (!request.signal.aborted)
        setError(e instanceof Error ? e.message : "용어 분석에 실패했습니다.");
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }
  function download(
    format: "json" | "csv" | "tfidf" | "cooccurrence" | "topics",
  ) {
    if (!result || disabled) return;
    const data =
      format === "json"
        ? JSON.stringify(result, null, 2)
        : format === "tfidf"
          ? tfidfCSV(result)
          : format === "cooccurrence"
            ? cooccurrenceCSV(result)
            : format === "topics"
              ? topicsCSV(result)
              : termCSV(result);
    const url = URL.createObjectURL(
      new Blob([data], {
        type:
          format === "json"
            ? "application/json;charset=utf-8"
            : "text/csv;charset=utf-8",
      }),
    );
    downloads.current.push(url);
    const link = document.createElement("a");
    link.href = url;
    link.download = ["tfidf", "cooccurrence", "topics"].includes(format)
      ? `sciencetalk-${format}-${context.run_id}.csv`
      : `sciencetalk-terms-${context.run_id}.${format}`;
    document.body.append(link);
    link.click();
    link.remove();
  }
  const group = speaker === "" ? result : result?.speakers[Number(speaker)];
  const visible =
    group?.terms.filter((row) =>
      `${row.term} ${row.pos}`
        .toLocaleLowerCase()
        .includes(search.toLocaleLowerCase()),
    ) || [];
  return (
    <details className="settings-card term-statistics">
      <summary>용어·화자별 빈도</summary>
      <p className="muted">
        저장된 검토 완료 발화만 분석합니다. 원문·검토본은 바뀌지 않습니다.
      </p>
      <fieldset disabled={disabled || loading} className="term-options">
        <legend>Kiwi 분석 설정</legend>
        <label className="field">
          LDA 토픽 수
          <select
            value={topicCount}
            onChange={(e) => {
              setTopicCount(
                Number(e.target.value) as NonNullable<
                  TermOptions["topic_count"]
                >,
              );
              setResult(null);
            }}
          >
            <option value={0}>사용 안 함</option>
            {[2, 3, 4, 5, 6].map((n) => (
              <option key={n} value={n}>
                {n}개
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          TF-IDF 문서 단위
          <select
            value={tfidfUnit}
            onChange={(e) => {
              setTfidfUnit(e.target.value as "utterance" | "speaker");
              setResult(null);
            }}
          >
            <option value="utterance">검토 완료 발화별</option>
            <option value="speaker">화자별 발화 묶음</option>
          </select>
        </label>
        <label className="field">
          품사 범위
          <select
            value={profile}
            onChange={(e) => {
              setProfile(e.target.value as TermOptions["profile"]);
              setResult(null);
            }}
          >
            <option value="nouns">명사·외국어</option>
            <option value="content">명사·외국어·동사·형용사·부사·어근</option>
          </select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={numbers}
            onChange={(e) => {
              setNumbers(e.target.checked);
              setResult(null);
            }}
          />{" "}
          숫자·수사 포함
        </label>
        <label className="field">
          제외어 (한 줄에 하나)
          <textarea
            rows={2}
            maxLength={6100}
            value={stopwords}
            onChange={(e) => {
              setStopwords(e.target.value);
              setResult(null);
            }}
          />
        </label>
        <button
          type="button"
          className="button secondary"
          onClick={() => void analyze()}
        >
          {loading ? "Kiwi 분석 중…" : "검토 완료본 분석"}
        </button>
      </fieldset>
      {disabled && <p role="status">편집 내용을 저장한 뒤 분석하세요.</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {result && !disabled && (
        <>
          <p role="status">
            분석 {result.counts.analyzed}발화 · 포함 형태소{" "}
            {result.included_tokens}개 · 용어 {result.unique_terms}개
          </p>
          <p className="muted">
            제외: 검토 전 {result.counts.needs_review} · 미해결{" "}
            {result.counts.unresolved} · 빈 검토본{" "}
            {result.counts.empty_reviewed}
          </p>
          {result.counts.analyzed === 0 ? (
            <p>
              검토 완료된 발화가 없습니다. 발화를 확인하고 검토 완료로
              저장하세요.
            </p>
          ) : (
            <>
              <div className="term-table-wrap">
                <table className="term-table">
                  <caption>화자별 분석량</caption>
                  <thead>
                    <tr>
                      <th scope="col">화자</th>
                      <th scope="col">분석 발화</th>
                      <th scope="col">포함 형태소</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.speakers.map((s) => (
                      <tr key={s.speaker}>
                        <th scope="row">{s.speaker}</th>
                        <td>{s.segment_count}</td>
                        <td>{s.included_tokens}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <label className="field">
                빈도 범위
                <select
                  value={speaker}
                  onChange={(e) => {
                    setSpeaker(e.target.value);
                    setLimit(50);
                  }}
                >
                  <option value="">전체 화자</option>
                  {result.speakers.map((s, i) => (
                    <option key={s.speaker} value={String(i)}>
                      {s.speaker}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                용어 검색
                <input
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setLimit(50);
                  }}
                />
              </label>
              <p className="muted">
                1,000형태소당 = 횟수 ÷ 이 범위의 포함 형태소{" "}
                {group?.included_tokens ?? 0}개 × 1,000. 같은 용어도 품사가
                다르면 별도 집계합니다.
              </p>
              <div className="term-table-wrap">
                <table className="term-table">
                  <caption>
                    {speaker === ""
                      ? "전체"
                      : result.speakers[Number(speaker)]?.speaker}{" "}
                    용어 빈도 · {visible.length}항목
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">용어</th>
                      <th scope="col">품사</th>
                      <th scope="col">횟수</th>
                      <th scope="col">포함 발화 수</th>
                      <th scope="col">1,000형태소당</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.slice(0, limit).map((row) => (
                      <tr key={`${row.term}:${row.pos}`}>
                        <th scope="row">
                          <button
                            type="button"
                            className="button text-button"
                            onClick={() => focus(row)}
                          >
                            {row.term}
                          </button>
                        </th>
                        <td>{row.pos}</td>
                        <td>{row.count}</td>
                        <td>{row.segment_count}</td>
                        <td>{row.per_1000.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {visible.length === 0 && <p>조건에 맞는 용어가 없습니다.</p>}
              {visible.length > limit && (
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => setLimit((n) => n + 50)}
                >
                  용어 더 보기
                </button>
              )}
            </>
          )}
          <TfidfResults analysis={result.tfidf} onTerm={focus} />
          <ResearchExplorer
            key={`explore:${focusSerial}`}
            result={result}
            transcript={transcript}
            focus={focusTerm}
            onNavigate={onNavigate}
            onPlay={onPlay}
          />
          <details>
            <summary>분석 기준·저장본 버전</summary>
            <p>
              Kiwi {result.engine.version} · 모델 {result.engine.model_version}{" "}
              ({result.engine.model_type}) · 구조 v{result.structure_revision}
            </p>
            <p>
              품사: {result.included_pos.join(", ")}. 기본형·품사 기준이며 자동
              오타 교정과 대소문자 통합은 사용하지 않습니다. 화자명은 저장된
              표기 기준입니다.
            </p>
            <p>
              JSON에는 빈도·TF-IDF 전체 결과·설정·발화 버전을 담습니다. CSV는
              빈도와 TF-IDF를 각각 내보냅니다.
            </p>
          </details>
          <div className="coverage-actions">
            <button
              type="button"
              className="button secondary"
              onClick={() => download("cooccurrence")}
            >
              동시출현 CSV
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => download("topics")}
            >
              토픽 CSV
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => download("tfidf")}
            >
              TF-IDF CSV
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => download("csv")}
            >
              분석 CSV
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() => download("json")}
            >
              분석 JSON
            </button>
          </div>
        </>
      )}
    </details>
  );
}
