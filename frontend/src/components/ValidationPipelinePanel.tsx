import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { ReviewContext, Transcript } from "../types";
import type {
  PipelineOptions,
  PipelinePage,
  PipelinePreview,
  PipelineReport,
  PipelineResult,
  StageStatus,
  EightStage,
  ValidationStage,
} from "../types/validation-pipeline";
import { useRetentionTask } from "../features/retention/useRetentionTask";
const stages: Record<ValidationStage, string> = {
  agreement: "ASR 일치",
  speech: "음성 구간",
  terms: "과학 용어",
  speaker: "겹침·화자",
  additional: "선택 추가 확인",
  human: "연구자 확인",
};
const eightStages: Record<EightStage, string> = {
  preprocess: "음성 전처리·VAD",
  providers: "다중 전사 결과",
  alignment: "정규화·시간 정렬",
  ...stages,
};
const statuses: Record<StageStatus, string> = {
  PASS: "문제 미발견",
  HOLD: "검토 필요",
  NOT_ANALYZED: "미분석",
  NOT_REQUESTED: "미요청",
};
const reasons: Record<string, string> = {
  THREE_TEXTS_AGREE: "세 결과 표기 일치",
  ALL_AVAILABLE_TEXTS_AGREE: "확보된 모든 결과 표기 일치",
  AGREED: "표기 일치",
  PARTIAL_AGREEMENT: "일부 일치",
  DISAGREEMENT: "제공자 불일치",
  MISSING_IN_ONE: "한 결과 누락 의심",
  MISSING_IN_MULTIPLE: "여러 결과 누락 의심",
  UNALIGNED: "정렬 미확정",
  INSUFFICIENT_EVIDENCE: "비교 근거 부족",
  NEGATION_DIFFERENCE: "부정 표현 차이",
  NUMBER_DIFFERENCE: "수치 차이",
  UNIT_DIFFERENCE: "단위 차이",
  DIRECTION_DIFFERENCE: "방향 표현 차이",
  MOCK_TEXT_NOT_FROM_AUDIO: "합성 문장은 음성 인식 결과가 아님",
  VAD_NOT_REQUESTED: "음성 검사 선택 안 함",
  ORIGINAL_AUDIO_UNAVAILABLE: "원본 음성 없음",
  VAD_ANALYSIS_FAILED: "음성 분석 실패",
  VAD_BUSY: "다른 음성 분석 중",
  VAD_ENGINE_UNAVAILABLE: "음성 분석 엔진 없음",
  VAD_TIMEOUT: "음성 분석 시간 초과",
  VAD_INTERSECTS_TEXT: "VAD 후보와 전사 구간 교차",
  NO_VAD_SUPPORT_NOT_PROOF_OF_SILENCE: "VAD 근거 없음 · 무음 확정 아님",
  IMPRECISE_TRANSCRIPT_TIMES: "정확한 전사 시각 부족",
  VAD_WITHOUT_PRECISE_TEXT_COVERAGE:
    "VAD 후보에 대응하는 정확한 전사 구간 없음",
  NO_PRECISE_TEXT_IN_VAD_RANGE: "정확한 전사 시각 대응 없음",
  NO_CATALOG: "등록 용어 자료 없음",
  AT_LEAST_TWO_TEXTS_REQUIRED: "두 제공자 이상의 결과 필요",
  TERM_NEAR_DISAGREEMENT: "용어 주변 불일치",
  NO_LITERAL_TERM_DIFFERENCE: "용어 표기 차이 미발견",
  ASR_METADATA_OVERLAP: "ASR 시각 겹침",
  SPEAKER_UNCERTAIN: "ASR 화자 미확정",
  NO_ASR_METADATA_RISK_FOUND: "ASR 메타데이터에서 위험 미발견",
  NO_DIARIZATION: "음향 화자 분리 미실행",
  NO_TEXT: "대조할 텍스트 없음",
  SELECT_SAVED_UNITS_FOR_LOCAL_CONTEXT: "저장 후 구간을 선택해 문맥 비교",
  NO_PROVIDER_CONTEXT: "제공자 문맥 없음",
  AT_LEAST_TWO_CONTEXTS_REQUIRED: "두 제공자 이상의 문맥 필요",
  CONTEXT_LIMIT: "문맥 길이 한도",
  SAVED_CONTEXT_DIFFERENCE: "저장된 앞뒤 문맥에 차이 있음",
  NO_SAVED_CONTEXT_DIFFERENCE: "저장된 앞뒤 문맥 차이 미발견",
  NO_SAVED_REVIEW_LINK: "저장 검토본과 연결 없음",
  HUMAN_UNRESOLVED: "연구자가 확인 불가능으로 저장",
  HUMAN_REVIEW_PENDING: "연구자 확인 전",
  HUMAN_MODIFIED: "연구자 수정 완료",
  HUMAN_CONFIRMED: "연구자 확인 완료",
  HUMAN_LISTENING_REQUIRED: "누락 후보 듣기·직접 확인 필요",
  SAVED_REVIEW_ONLY: "ASR 근거가 연결되지 않은 저장 발화",
  VAD_GAP: "VAD가 전사로 덮이지 않은 구간",
  TIMING_MISSING: "시작·종료 시각 없음",
  TIME_ALIGNMENT_UNCERTAIN: "시간 정렬 불확실",
  LONG_SEGMENT: "20초 이상 긴 발화 후보",
  FIXED_CHUNK_DURATION: "고정 30초 조각 의심",
  TEXT_DISAGREEMENT: "전사문 불일치",
  PROVIDER_MISSING: "제공자 결과 누락 의심",
  OVERLAPPING_SEGMENTS: "같은 제공자의 구간 겹침",
};
const percent = (v: number | null) =>
  v === null ? "—" : `${(v * 100).toFixed(1)}%`;
const clock = (ms: number | null) =>
  ms === null
    ? "시각 미상"
    : `${Math.floor(ms / 60000)}:${((ms / 1000) % 60).toFixed(1).padStart(4, "0")}`;
interface Props {
  context: ReviewContext;
  transcript?: Transcript;
  disabled?: boolean;
  onNavigate?: (id: string) => void;
  onPlay?: (range: { start_ms: number; end_ms: number }) => void;
}
export default function ValidationPipelinePanel(props: Props) {
  return (
    <PipelineForm
      key={`${props.context.project_id}-${props.context.job_id}-${props.context.run_id}`}
      {...props}
    />
  );
}
function PipelineForm({
  context,
  transcript,
  disabled = false,
  onNavigate,
  onPlay,
}: Props) {
  const task = useRetentionTask();
  const [glossary, setGlossary] = useState(""),
    [vad, setVad] = useState(true),
    [mode, setMode] = useState(1),
    [label, setLabel] = useState("통합 검증");
  const [preview, setPreview] = useState<PipelinePreview | null>(null),
    [report, setReport] = useState<PipelineReport | null>(null),
    [page, setPage] = useState<PipelinePage | null>(null);
  const [selected, setSelected] = useState<string[]>([]),
    [filter, setFilter] = useState("all"),
    [limit, setLimit] = useState(20);
  const urls = useRef<string[]>([]);
  useEffect(
    () => () => urls.current.forEach((url) => URL.revokeObjectURL(url)),
    [],
  );
  const result = preview?.result || report?.result;
  const expected = result?.capture.review;
  const stale = Boolean(
    transcript &&
    expected &&
    (expected.structure_revision !== (transcript.structure_revision || 0) ||
      Object.entries(expected.segment_revisions).some(
        ([id, revision]) => transcript.all_segment_revisions?.[id] !== revision,
      )),
  );
  const locked = disabled || task.busy;
  const options: PipelineOptions = {
    glossary: glossary
      .split(/[,\n]/)
      .map((s) => s.trim())
      .filter(Boolean),
    perform_vad: vad,
    vad_mode: mode,
  };
  function invalidate() {
    setPreview(null);
    setSelected([]);
    task.setError("");
  }
  function show(value: PipelinePreview) {
    setPreview(value);
    setSelected([]);
    setLimit(20);
  }
  function open(value: PipelineReport) {
    setReport(value);
    setPreview(null);
    setSelected([]);
    setLimit(20);
  }
  function load(cursor = "") {
    void task.run(
      (signal) => api.pipelineReports(context, cursor, signal),
      (value) =>
        setPage((old) =>
          old && cursor
            ? { ...value, items: [...old.items, ...value.items] }
            : value,
        ),
    );
  }
  function save() {
    if (!preview) return;
    const result = preview.result;
    const data = {
      ...result.capture.options,
      parent_report_id: result.parent_report_id,
      selected_units: result.selected_units,
      label,
      source_fingerprint: result.source_fingerprint,
      expected_result_sha256: preview.result_sha256,
    };
    void task.run(
      (signal) =>
        api.savePipeline(
          context,
          { ...data, request_id: task.id(data) },
          signal,
        ),
      open,
      true,
    );
  }
  const rows = (result?.units || []).filter(
    (row) =>
      filter === "all" ||
      (filter === "review" && row.needs_review) ||
      (filter === "high" && row.priority === "high") ||
      (filter === "normal" && row.priority === "normal") ||
      (filter === "low" && row.priority === "low"),
  );
  return (
    <details className="panel validation-pipeline">
      <summary>통합 검증·검토 우선순위</summary>
      <p className="muted">
        저장된 전사·검토본을 여섯 단계로 대조합니다. 자동 문제 미발견은 연구자
        확인과 별개입니다.
      </p>
      <fieldset disabled={locked}>
        <legend>분석 설정</legend>
        <label className="field">
          중요 표현 (쉼표·줄바꿈)
          <textarea
            maxLength={6100}
            value={glossary}
            onChange={(e) => {
              setGlossary(e.target.value);
              invalidate();
            }}
          />
        </label>
        <label>
          <input
            type="checkbox"
            checked={vad}
            onChange={(e) => {
              setVad(e.target.checked);
              invalidate();
            }}
          />
          로컬 VAD 음성 검사
        </label>
        <label>
          VAD 모드
          <select
            value={mode}
            onChange={(e) => {
              setMode(Number(e.target.value));
              invalidate();
            }}
          >
            {[0, 1, 2, 3].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <button
          onClick={() =>
            void task.run(
              (signal) => api.previewPipeline(context, options, signal),
              show,
            )
          }
        >
          통합 검증 미리보기
        </button>
      </fieldset>
      <button disabled={task.busy} onClick={() => load()}>
        저장 검증 불러오기
      </button>
      {disabled && (
        <p className="muted">
          편집 내용 저장 후 분석·구간 이동을 사용할 수 있습니다.
        </p>
      )}
      {task.busy && <p role="status">처리 중…</p>}
      {task.error && (
        <p role="alert" className="error">
          {task.error}
        </p>
      )}
      {page && (
        <section aria-label="저장 검증 목록">
          {!page.items.length && <p>저장된 검증 보고서가 없습니다.</p>}
          {page.items.map((row) => (
            <p key={row.id}>
              <button
                disabled={task.busy}
                onClick={() =>
                  void task.run(
                    (signal) => api.pipelineReport(context, row.id, signal),
                    open,
                  )
                }
              >
                {row.label} · {row.created_at}
              </button>
            </p>
          ))}
          {page.next_cursor && (
            <button
              disabled={task.busy}
              onClick={() => load(page.next_cursor!)}
            >
              검증 보고서 더 보기
            </button>
          )}
        </section>
      )}
      {result && (
        <section aria-label="통합 검증 결과">
          <h3>
            {preview
              ? "검증 미리보기 · 미저장"
              : `${report?.label} · 저장 당시 읽기 전용`}
          </h3>
          <p>
            {result.mode === "mock" ? "합성 모의 자료" : "실제 저장 결과"} ·
            실행 v{result.capture.run_revision} · 자료 버전{" "}
            {result.source_fingerprint.slice(0, 12)}
          </p>
          {stale && (
            <p role="status">
              현재 저장 검토본과 버전이 다릅니다. 전체 검증을 새로 실행하세요.
            </p>
          )}
          <p className="muted">
            공식 교육과정 출처 확인·음향 화자 분리는 미실행입니다. VAD는 누락
            후보이며 발화나 무음을 확정하지 않습니다. 합성 전사에는 실제 음성
            근거를 붙이지 않습니다.
          </p>
          <p>
            등록 용어 {result.capture.catalog.term_count}개 ·{" "}
            {result.capture.catalog.source?.title || "자료 없음"}
            {result.vad_reason &&
              ` · ${reasons[result.vad_reason] || result.vad_reason}`}
          </p>
          <PipelineSummary result={result} />
          {preview && (
            <div>
              <label>
                검증 보고서 이름
                <input
                  maxLength={100}
                  value={label}
                  disabled={locked}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </label>
              <button
                disabled={locked || stale || !preview.writable || !label.trim()}
                onClick={save}
              >
                검증 보고서 저장
              </button>
              {!preview.writable && (
                <p>공유/보관 자료는 새 보고서를 저장할 수 없습니다.</p>
              )}
            </div>
          )}
          {!preview && report && (
            <div>
              {(["json", "csv"] as const).map((format) => (
                <button
                  key={format}
                  disabled={task.busy}
                  onClick={() =>
                    void task.run(
                      (signal) =>
                        api.exportPipeline(context, report.id, format, signal),
                      (file) => {
                        if (file) urls.current.push(file.url);
                      },
                    )
                  }
                >
                  검증 {format.toUpperCase()}
                </button>
              ))}
              <p className="muted">
                {report.created_at} · SHA-256{" "}
                {report.report_sha256.slice(0, 12)}
              </p>
            </div>
          )}
          <label>
            검증 구간 보기
            <select
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setLimit(20);
              }}
            >
              <option value="all">전체</option>
              <option value="review">연구자 확인 전</option>
              <option value="high">우선 검토</option>
              <option value="normal">보통 우선순위</option>
              <option value="low">낮은 우선순위</option>
            </select>
          </label>
          <p>
            {rows.length}개 중 {Math.min(limit, rows.length)}개 표시 · 선택{" "}
            {selected.length}/25개
          </p>
          <button
            disabled={
              locked || stale || Boolean(preview) || !report || !selected.length
            }
            onClick={() => {
              if (report)
                void task.run(
                  (signal) =>
                    api.previewPipeline(
                      context,
                      {
                        ...report.result.capture.options,
                        parent_report_id: report.id,
                        selected_units: selected,
                      },
                      signal,
                    ),
                  show,
                );
            }}
          >
            선택 구간 문맥 재분석
          </button>
          <p className="muted">
            보고서 저장 후 선택합니다. 같은 결과의 앞뒤 문맥을 다시 비교하며 새
            음성 인식·독립 정답 근거를 추가하지 않습니다.
          </p>
          {rows.slice(0, limit).map((row) => (
            <article key={row.id} className="validation-unit">
              <label>
                <input
                  type="checkbox"
                  aria-label={`검증 구간 ${row.id} 선택`}
                  checked={selected.includes(row.id)}
                  disabled={
                    locked ||
                    Boolean(preview) ||
                    stale ||
                    !report ||
                    (selected.length >= 25 && !selected.includes(row.id))
                  }
                  onChange={(e) =>
                    setSelected(
                      e.target.checked
                        ? [...selected, row.id]
                        : selected.filter((id) => id !== row.id),
                    )
                  }
                />
                {row.id} · {clock(row.start_ms)}–{clock(row.end_ms)} ·{" "}
                {row.priority === "high"
                  ? "우선 검토"
                  : row.priority === "low"
                    ? "자동 후보"
                    : "검토 대상"}{" "}
                · {row.human_confirmed ? "연구자 확인 완료" : "연구자 확인 전"}
              </label>
              {row.priority_reason_labels && row.priority_reason_labels.length > 0 && (
                <p className="muted">우선순위 근거: {row.priority_reason_labels.join(" · ")}</p>
              )}
              {row.review_dimensions && (
                <p className="muted">
                  전사 {row.review_dimensions.transcript} · 화자 {row.review_dimensions.speaker} · 경계 {row.review_dimensions.boundary} · 연구자 {row.review_dimensions.researcher}
                </p>
              )}
              {onPlay && row.start_ms !== null && row.end_ms !== null && (
                <button
                  disabled={locked || stale}
                  onClick={() =>
                    onPlay({ start_ms: row.start_ms!, end_ms: row.end_ms! })
                  }
                >
                  {row.id} 구간 듣기
                </button>
              )}
              {onNavigate &&
                row.review_ids.map((id) => (
                  <button
                    key={id}
                    disabled={
                      locked ||
                      stale ||
                      !transcript?.segments.some((s) => s.id === id)
                    }
                    onClick={() => onNavigate(id)}
                  >
                    {row.id} 발화 보기 · {id}
                  </button>
                ))}
              <details>
                <summary>{row.id} 검사 근거</summary>
                <ol>
                  {(row.pipeline_stages
                    ? (Object.keys(eightStages) as EightStage[])
                    : (Object.keys(stages) as ValidationStage[])
                  ).map((key) => {
                    const evidence = row.pipeline_stages?.[key] || row.stages[key as ValidationStage];
                    if (!evidence) return null;
                    return (
                    <li key={key}>
                      <strong>
                        {eightStages[key]}:{" "}
                        {key === "human" && evidence.status === "PASS"
                          ? "연구자 완료"
                          : statuses[evidence.status]}
                      </strong>{" "}
                      ·{" "}
                      {evidence.reasons
                        .map((reason) => reasons[reason] || reason)
                        .join(" · ")}
                      {evidence.pairs?.map((pair) => (
                        <p key={pair.providers.join("-")}>
                          {pair.providers.join(" / ")} · 문맥 어절 편집 거리{" "}
                          {pair.word_edit_distance}
                        </p>
                      ))}
                    </li>
                    );
                  })}
                </ol>
                {row.candidates.map((candidate) => (
                  <div key={candidate.provider}>
                    <strong>{candidate.provider}</strong>
                    <p
                      style={{
                        whiteSpace: "pre-wrap",
                        overflowWrap: "anywhere",
                      }}
                    >
                      {candidate.text}
                    </p>
                  </div>
                ))}
                {row.terms.length > 0 && (
                  <p>주변 용어: {row.terms.join(", ")}</p>
                )}
              </details>
            </article>
          ))}
          {limit < rows.length && (
            <button onClick={() => setLimit((old) => old + 20)}>
              검증 구간 더 보기
            </button>
          )}
        </section>
      )}
    </details>
  );
}
function PipelineSummary({ result }: { result: PipelineResult }) {
  const value = result.summary;
  return (
    <section aria-label="단계별 검증 통계">
      <p>
        전체 {value.total_units}개 · 자동 후보 {value.automatic_candidates}개 ·
        우선 검토 {value.high_priority}개 · 연구자 확인 {value.human_confirmed}/
        {value.total_units} ({percent(value.human_confirmation_rate)}) · 보통 {value.normal_priority ?? 0}개 · 낮음 {value.low_priority ?? 0}개
      </p>
      <div style={{ overflowX: "auto" }}>
        <table>
          <caption>단계별 분석 가능한 구간 중 문제 미발견 비율</caption>
          <thead>
            <tr>
              <th>단계</th>
              <th>문제 미발견/판정 가능</th>
              <th>검토 필요</th>
              <th>미분석</th>
              <th>미요청</th>
            </tr>
          </thead>
          <tbody>
            {(value.eight_stages
              ? (Object.keys(eightStages) as EightStage[])
              : (Object.keys(stages) as ValidationStage[])
            ).map((key) => {
              const row = value.eight_stages?.[key as EightStage] || value.stages[key as ValidationStage] || {
                PASS: 0,
                HOLD: 0,
                NOT_ANALYZED: value.total_units,
                NOT_REQUESTED: 0,
                denominator: 0,
                pass_rate: null,
              };
              return (
                <tr key={key}>
                  <th>{eightStages[key]}</th>
                  <td>
                    {row.PASS}/{row.denominator} · {percent(row.pass_rate)}
                  </td>
                  <td>{row.HOLD}</td>
                  <td>{row.NOT_ANALYZED}</td>
                  <td>{row.NOT_REQUESTED}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <details>
        <summary>누적 자동 검사 분모</summary>
        {value.cumulative.map((row) => (
          <p key={row.through}>
            {stages[row.through]}까지: 통과 {row.passed}/전체 {row.total} (
            {percent(row.rate)}) · 모두 판정 가능 {row.eligible}개 (
            {percent(row.eligible_rate)})
          </p>
        ))}
      </details>
    </section>
  );
}
