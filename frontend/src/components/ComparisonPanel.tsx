import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { ReviewContext } from "../types";
import type {
  ComparisonReport,
  ComparisonStatus,
  EvaluationResult,
} from "../types/validation";

const states: Record<ComparisonStatus, string> = {
  AGREED: "모든 결과 일치",
  PARTIAL_AGREEMENT: "일부 일치",
  DISAGREEMENT: "불일치",
  MISSING_IN_ONE: "1개 결과 누락 의심",
  MISSING_IN_MULTIPLE: "여러 결과 누락 의심",
  UNALIGNED: "정렬 확인 필요",
  INSUFFICIENT_EVIDENCE: "비교 근거 부족",
};
const providers: Record<string, string> = {
  cloudflare: "Cloudflare",
  google: "Google",
  openrouter: "OpenRouter",
  clova: "CLOVA Note",
};
const providerRoles: Record<string, string> = {
  cloudflare: "자동 ASR",
  google: "자동 ASR",
  clova: "가져온 연구 전사",
  openrouter: "과거 결과",
};
const providerStatusLabels: Record<string, string> = {
  AVAILABLE: "결과 있음",
  PROVIDER_NOT_RUN: "미실행",
  PROVIDER_FAILED: "실패",
  ALIGNMENT_UNCERTAIN: "정렬 불확실",
  ADJACENT_INCLUDED: "인접 발화 포함",
  POSSIBLE_OMISSION: "누락 의심(확정 아님)",
  NOT_ANALYZED: "분석하지 않음",
};
const reasons: Record<string, string> = {
  NEGATION_DIFFERENCE: "부정 표현 차이",
  NUMBER_DIFFERENCE: "수치 차이",
  UNIT_DIFFERENCE: "단위 차이",
  TERM_DIFFERENCE: "용어 차이",
  DIRECTION_DIFFERENCE: "방향 표현 차이",
  SPACING_DIFFERENCE: "띄어쓰기 차이",
  COARSE_TIMESTAMPS: "조각 단위 시간",
  OVERLAPPING_SEGMENTS: "같은 제공자의 구간 겹침",
  SPEAKER_UNCERTAIN: "화자 미확정",
  ALIGNMENT_LIMIT: "비교 크기 한도",
  START_ONLY_TIMESTAMPS: "시작 시각만 제공",
  TIMING_MISSING: "시작·종료 시각 없음",
  TIME_ALIGNMENT_UNCERTAIN: "시간 정렬 불확실",
  LONG_SEGMENT: "20초 이상 긴 발화 후보",
  FIXED_CHUNK_DURATION: "고정 30초 조각 의심",
  TEXT_DISAGREEMENT: "전사문 불일치",
  PROVIDER_MISSING: "제공자 결과 누락 의심",
};
const boundaryReasons: Record<string, string> = {
  provider_timestamps: "제공자 타임스탬프",
  clova_start_only: "CLOVA 시작 시각",
  vad_candidate: "VAD 후보 경계",
  observed: "관측된 종료",
  next_observed_start: "다음 시작 시각으로 추정",
  coarse_segment_end: "거친 ASR 조각 종료로 추정",
  recording_duration: "원본 길이로 추정",
};
const percent = (value: number | null) =>
  value === null ? "—" : `${(value * 100).toFixed(1)}%`;
const clock = (ms: number | null) =>
  ms === null
    ? "시간 미상"
    : `${Math.floor(ms / 60000)}:${((ms / 1000) % 60).toFixed(1).padStart(4, "0")}`;

export function EvaluationPanel() {
  const [reference, setReference] = useState("");
  const [hypothesis, setHypothesis] = useState("");
  const [result, setResult] = useState<EvaluationResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  return (
    <details className="evaluation-panel">
      <summary>정답 전사와 비교</summary>
      <p className="muted">
        허가된 정답 전사를 사용하세요. 입력은 서버에 보관하지 않습니다.
      </p>
      <label className="field">
        정답 전사
        <textarea
          maxLength={10000}
          value={reference}
          disabled={busy}
          onChange={(e) => {
            setReference(e.target.value);
            setResult(null);
          }}
        />
      </label>
      <label className="field">
        평가할 전사
        <textarea
          maxLength={10000}
          value={hypothesis}
          disabled={busy}
          onChange={(e) => {
            setHypothesis(e.target.value);
            setResult(null);
          }}
        />
      </label>
      <button
        className="button secondary"
        disabled={busy || (!reference && !hypothesis)}
        onClick={async () => {
          setBusy(true);
          setResult(null);
          setError("");
          try {
            const next = await api.evaluate(reference, hypothesis);
            if (alive.current) setResult(next);
          } catch (e) {
            if (alive.current)
              setError(e instanceof Error ? e.message : "평가 실패");
          } finally {
            if (alive.current) setBusy(false);
          }
        }}
      >
        {busy ? "계산 중…" : "오류율 계산"}
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {result && (
        <div role="status" className="evaluation-result">
          {(["cer", "wer"] as const).map((key) => (
            <p key={key}>
              <strong>
                {key.toUpperCase()} {percent(result[key].rate)}
              </strong>{" "}
              · 오류 {result[key].errors} / 정답 {result[key].reference_units} (
              {key === "cer" ? "공백 제외 문자" : "어절"}) · 대치{" "}
              {result[key].substitutions} · 삭제 {result[key].deletions} · 삽입{" "}
              {result[key].insertions}
            </p>
          ))}
          <p className="muted">
            NFC 정규화 · 대소문자·문장부호 유지. 정답이 비면 비율을 계산하지
            않습니다. 삽입이 많으면 100%를 넘을 수 있습니다.
          </p>
        </div>
      )}
    </details>
  );
}

export default function ComparisonPanel({
  context,
}: {
  context: ReviewContext;
}) {
  const [open, setOpen] = useState(false);
  const [report, setReport] = useState<ComparisonReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [terms, setTerms] = useState("");
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [download, setDownload] = useState("");
  const downloadRef = useRef("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (downloadRef.current) URL.revokeObjectURL(downloadRef.current);
    };
  }, []);
  async function load() {
    setBusy(true);
    setError("");
    try {
      const next = await api.compareRun(
        context,
        terms
          .split(/[,\n]/)
          .map((t) => t.trim())
          .filter(Boolean),
      );
      if (!alive.current) return;
      setReport(next);
      setPage(0);
      if (downloadRef.current) URL.revokeObjectURL(downloadRef.current);
      downloadRef.current = "";
      setDownload("");
    } catch (e) {
      if (alive.current)
        setError(e instanceof Error ? e.message : "결과 비교 실패");
    } finally {
      if (alive.current) setBusy(false);
    }
  }
  const filtered =
    report?.segments.filter(
      (row) =>
        (filter === "all" ||
            (filter === "review"
            ? !row.auto_pass
              : filter === "high" || filter === "normal" || filter === "low"
                ? row.priority === filter
            : filter === "risk"
              ? row.flags.some((f) =>
                  [
                    "NEGATION_DIFFERENCE",
                    "NUMBER_DIFFERENCE",
                    "UNIT_DIFFERENCE",
                    "TERM_DIFFERENCE",
                    "DIRECTION_DIFFERENCE",
                  ].includes(f),
                )
              : row.status === filter)) &&
        (!search || row.candidates.some((c) => c.text.includes(search))),
    ) || [];
  const currentPage = Math.min(
    page,
    Math.max(0, Math.ceil(filtered.length / 20) - 1),
  );
  return (
    <section className="comparison-panel" aria-label="전사 결과 비교">
      <button
        className="button secondary"
        aria-expanded={open}
        disabled={busy}
        onClick={() => {
          setOpen(!open);
          if (!open && !report) void load();
        }}
      >
        결과 비교
      </button>
      {open && (
        <div className="comparison-body">
          <div className="comparison-controls">
            <label className="field">
              검토 용어 (쉼표로 구분)
              <input
                value={terms}
                maxLength={6000}
                disabled={busy}
                onChange={(e) => setTerms(e.target.value)}
                placeholder="예: 질량, 가속도"
              />
            </label>
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => void load()}
            >
              {busy ? "비교 중…" : "다시 비교"}
            </button>
          </div>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {report && (
            <>
              <p className="comparison-notice">
                {report.mode === "mock"
                  ? "합성 결과 · 실제 음성 비교 아님"
                  : "저장된 실제 전사 비교"}{" "}
                · {report.successful_providers.length}개 전사 결과 · 연구자 확인
                필요
              </p>
              <p className="muted">
                비교 결과는 연구자 판단을 돕는 참고 자료이며 정답이나 자동 합의가 아닙니다.
              </p>
              {report.summary.automatic_asr_consensus && (
                <p className="comparison-notice">
                  자동 ASR 합의: 완전 일치 {report.summary.automatic_asr_consensus.full_match_units}개 · 부분 일치 {report.summary.automatic_asr_consensus.partial_match_units}개 · 불일치 {report.summary.automatic_asr_consensus.disagreement_units}개 · 정렬 불확실 {report.summary.automatic_asr_consensus.uncertain_units}개
                </p>
              )}
              {report.normalization_policy && <p className="muted">비교 정규화: {report.normalization_policy}</p>}
              {report.glossary.length > 0 && (
                <p className="muted">
                  적용한 검토 용어: {report.glossary.join(", ")}
                </p>
              )}
              {report.successful_providers.length < 2 && (
                <p role="status">
                  완료된 제공자가 2개 미만입니다. 다중 ASR 합의로 표시하지
                  않습니다.
                </p>
              )}
              <div className="comparison-stats" aria-label="비교 통계">
                <p>
                  <strong>
                    {report.summary.auto_pass_units} /{" "}
                    {report.summary.total_units}
                  </strong>{" "}
                  모든 결과 문자 일치 ({percent(report.summary.auto_pass_rate)})
                </p>
                <p>
                  <strong>{report.summary.review_units}</strong> 검토 필요
                </p>
                <p>
                  <strong>{report.summary.comparable_units}</strong> 정렬·비교
                  가능
                </p>
                <p>
                  <strong>{report.summary.high_priority ?? 0}</strong> 높은 우선순위 · {report.summary.normal_priority ?? 0} 보통 · {report.summary.low_priority ?? 0} 낮음
                </p>
              </div>
              {report.boundary_reconstruction && (
                <details className="boundary-candidates" open={report.boundary_reconstruction.candidates.length > 0}>
                  <summary>
                    발화 경계 후보 {report.boundary_reconstruction.candidates.length}개 · 자동 분할하지 않음
                  </summary>
                  <p className="muted">
                    관측된 제공자·CLOVA 시작 시각을 이용한 검토 후보입니다. 텍스트는 자동으로 잘라 저장하지 않으며,
                    기존 수정본은 그대로 보존됩니다.
                  </p>
                  {report.boundary_reconstruction.limitations.map((item) => (
                    <p className="muted" key={item}>{item}</p>
                  ))}
                  <div className="comparison-units">
                    {report.boundary_reconstruction.candidates.slice(0, 100).map((candidate) => (
                      <article className="comparison-unit" key={candidate.id}>
                        <div className="panel-heading">
                          <strong>{clock(candidate.start_ms)}–{clock(candidate.end_ms)}</strong>
                          <span>{candidate.boundary_confidence === "HIGH" ? "근거 높음" : candidate.boundary_confidence === "MEDIUM" ? "확인 권장" : "불확실"}</span>
                        </div>
                        <p className="muted">
                          {boundaryReasons[candidate.boundary_source] || candidate.boundary_source} · 종료 {boundaryReasons[candidate.end_source] || candidate.end_source}
                          {candidate.split_required ? " · 연구자 분할 필요" : " · 원본 구간과 일치"}
                        </p>
                        <p className="muted">
                          제공자 대응 {Object.entries(candidate.provider_mappings).map(([provider, ids]) => `${providers[provider] || provider} ${ids.length}개`).join(" · ") || "없음"}
                          {candidate.speaker_status === "UNCERTAIN" && " · 복수 화자 후보"}
                        </p>
                        {candidate.speaker_candidates.length > 0 && (
                          <p className="muted">
                            화자 후보 {candidate.speaker_candidates.map((speaker) => speaker.evidence[0]?.label || speaker.speaker_id).join(" · ")}
                            {candidate.speaker_status !== "CANDIDATE" && " · 연구자 확인 필요"}
                          </p>
                        )}
                      </article>
                    ))}
                  </div>
                  {report.boundary_reconstruction.candidates.length > 100 && (
                    <p className="muted">화면에는 처음 100개만 표시합니다. 전체 후보는 비교 JSON에 포함됩니다.</p>
                  )}
                </details>
              )}
              <details>
                <summary>계산 기준</summary>
                <p>
                  분모는 겹치는 시간 구간을 묶은 비교 단위 수입니다. 확보된 결과의 문자
                  일치는 수치·부정 등 차이와 조각 시간 표시가 없는 구간만
                  집계하며 정확도나 연구자 확인율이 아닙니다.
                </p>
                <p>
                  비교 가능한 단위 기준{" "}
                  {percent(report.summary.comparable_pass_rate)} · 시간 기준{" "}
                  {percent(report.summary.duration_pass_rate)} (
                  {(report.summary.auto_pass_duration_ms / 1000).toFixed(1)} /{" "}
                  {(report.summary.timed_duration_ms / 1000).toFixed(1)}초).
                  시간 미상은 시간 분모에서 제외합니다. 음성이 없는 시간은
                  분석하지 않습니다.
                </p>
                <p>
                  VAD·교육과정 DB·화자 분리·추가 전사는 실행하지 않았습니다.
                  검토 용어는 사용자가 지정한 목록입니다.
                </p>
              </details>
              <div className="comparison-controls">
                <label className="field">
                  비교 필터
                  <select
                    value={filter}
                    onChange={(e) => {
                      setFilter(e.target.value);
                      setPage(0);
                    }}
                  >
                    <option value="all">전체</option>
                    <option value="review">검토 필요</option>
                    <option value="high">높은 우선순위</option>
                    <option value="normal">보통 우선순위</option>
                    <option value="low">낮은 우선순위</option>
                    <option value="risk">중요 표현 차이</option>
                    {Object.entries(states).map(([key, label]) => (
                      <option value={key} key={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  전사 검색
                  <input
                    value={search}
                    onChange={(e) => {
                      setSearch(e.target.value);
                      setPage(0);
                    }}
                  />
                </label>
                <button
                  className="button secondary"
                  onClick={() => {
                    if (downloadRef.current)
                      URL.revokeObjectURL(downloadRef.current);
                    downloadRef.current = URL.createObjectURL(
                      new Blob([JSON.stringify(report, null, 2)], {
                        type: "application/json;charset=utf-8",
                      }),
                    );
                    setDownload(downloadRef.current);
                  }}
                >
                  비교 JSON 준비
                </button>
                {download && (
                  <a
                    className="button text-button"
                    href={download}
                    download={`sciencetalk-comparison-${context.run_id}.json`}
                  >
                    비교 JSON 받기
                  </a>
                )}
              </div>
              <div className="comparison-units">
                {filtered
                  .slice(currentPage * 20, currentPage * 20 + 20)
                  .map((row) => (
                    <article className="comparison-unit" key={row.id}>
                      <div className="panel-heading">
                        <strong>{states[row.status]}</strong>
                        <span>
                          {clock(row.start_ms)}–{clock(row.end_ms)}
                        </span>
                      </div>
                      <p className="muted">
                        검토 우선순위 {row.priority === "high" ? "높음" : row.priority === "normal" ? "보통" : "낮음"} ({row.priority_score ?? 0})
                        {row.priority_reason_labels?.length ? ` · ${row.priority_reason_labels.join(" · ")}` : ""}
                      </p>
                      {row.agreement_evidence && (
                        <p className="muted">
                          동일 문구 {row.agreement_evidence.exact_text_support}/{row.agreement_evidence.represented_providers}개 · {row.agreement_detail?.level === "PARTIAL" ? `공통 어절 ${row.agreement_detail.common_word_count}개` : row.agreement_detail?.level === "FULL" ? "전체 문구 일치" : "일치 근거 없음"} · 정렬 {row.alignment_confidence === "HIGH" ? "높음" : row.alignment_confidence === "MEDIUM" ? "확인 권장" : "불확실"} · 다수결은 정답 아님
                        </p>
                      )}
                      {row.automatic_asr_agreement && (
                        <p className="muted">
                          Whisper·Google 자동 합의: {row.automatic_asr_agreement.status === "FULL" ? "완전 일치" : row.automatic_asr_agreement.status === "PARTIAL" ? `부분 일치 · 공통 어절 ${row.automatic_asr_agreement.common_word_count}개` : row.automatic_asr_agreement.status === "DISAGREEMENT" ? "불일치" : "비교 불가"}
                        </p>
                      )}
                      {row.flags.length > 0 && (
                        <p className="comparison-flags">
                          {row.flags.map((f) => reasons[f] || f).join(" · ")}
                        </p>
                      )}
                      {row.provider_statuses && (
                        <p className="muted">
                          제공자 상태: {Object.entries(row.provider_statuses).map(([provider, value]) => `${providers[provider] || provider} ${providerStatusLabels[value.status] || value.status}`).join(" · ")}
                        </p>
                      )}
                      {row.candidates.map((c, candidateIndex) => {
                        const normalized = c.text.replace(/\s+/g, " ").trim();
                        const first = row.candidates.find((item) => item.text.trim())?.text.replace(/\s+/g, " ").trim();
                        const matchClass = normalized && first && normalized === first ? "candidate-exact" : normalized ? "candidate-different" : "candidate-missing";
                        return (
                        <div className="comparison-candidate" key={c.provider}>
                          <strong>{providers[c.provider] || c.provider} · {providerRoles[c.provider] || "전사 결과"}</strong>
                          <p className={matchClass}>
                            {c.text ||
                              (row.missing_providers.includes(c.provider)
                                ? "이 구간의 전사 없음"
                                : "대응 구간 확인 필요")}
                          </p>
                        </div>
                        );
                      })}
                      {row.word_vote && (
                        <details>
                          <summary>투표 후보 · 정답 아님</summary>
                          <p>어절: {row.word_vote.text || "빈 후보"}</p>
                          <p>
                            문자 (공백 제외):{" "}
                            {row.character_vote?.text || "빈 후보"}
                          </p>
                          <p>
                            다수 미확정: 어절 {row.word_vote.unresolved_count}곳
                            · 문자 {row.character_vote?.unresolved_count}곳
                          </p>
                        </details>
                      )}
                    </article>
                  ))}
              </div>
              {!filtered.length && <p>해당 구간이 없습니다.</p>}
              {filtered.length > 20 && (
                <nav className="comparison-controls" aria-label="비교 페이지">
                  <button
                    className="button secondary"
                    disabled={currentPage === 0}
                    onClick={() => setPage(currentPage - 1)}
                  >
                    이전
                  </button>
                  <span>
                    {currentPage + 1} / {Math.ceil(filtered.length / 20)}
                  </span>
                  <button
                    className="button secondary"
                    disabled={(currentPage + 1) * 20 >= filtered.length}
                    onClick={() => setPage(currentPage + 1)}
                  >
                    다음
                  </button>
                </nav>
              )}
            </>
          )}
          <EvaluationPanel />
        </div>
      )}
    </section>
  );
}
