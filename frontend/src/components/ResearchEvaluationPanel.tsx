import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { ReviewContext } from "../types";
import type { StudyCondition } from "../types/study-timing";
import type {
  Assessment,
  EvaluationInput,
  EvaluationPage,
  EvaluationReport,
  EvaluationResult,
  EvaluationSources,
  GoldUnit,
  UnitScore,
} from "../types/research-evaluation";
import { useRetentionTask } from "../features/retention/useRetentionTask";
import EvaluationResults, {
  evaluationConditions,
  evaluationLabels,
} from "./EvaluationResults";
import type { PipelinePage } from "../types/validation-pipeline";

const emptyUnit = (text = ""): GoldUnit => ({
  id: crypto.randomUUID(),
  text,
  speaker: "",
  negation_check: false,
  terms: [],
  overlap: false,
});
const emptyScore = (): UnitScore => ({
  presence: "unscored",
  reviewed: "unscored",
  negation: "unscored",
  terms: [],
  speaker: "unscored",
  overlap: "unscored",
});
const emptyAssessment = (): Assessment => ({
  scores: {},
  timing_sessions: [],
  time_basis: "",
});
// Public synthetic reference; never derive a gold reference from the selected ASR.
const example = [
  "같은 높이에서 공을 떨어뜨리면 어떻게 될까?",
  "무거운 공이 더 빨리 떨어지는 건 아니야.",
  "공기 저항이 없으면 질량과 관계없이 같이 떨어져.",
  "그럼 높이를 두 배로 하면 시간도 두 배야?",
  "아니, 시간의 제곱에 비례해서 이동 거리가 늘어나.",
  "다시 실험해서 측정값을 비교해 보자.",
];
export default function ResearchEvaluationPanel({
  context,
}: {
  context: ReviewContext;
}) {
  return (
    <ResearchEvaluationForm
      key={`${context.project_id}-${context.job_id}-${context.run_id}`}
      context={context}
    />
  );
}
function ResearchEvaluationForm({ context }: { context: ReviewContext }) {
  const task = useRetentionTask();
  const [validationPage, setValidationPage] = useState<PipelinePage | null>(
      null,
    ),
    [validationId, setValidationId] = useState("");
  const [sources, setSources] = useState<EvaluationSources | null>(null),
    [page, setPage] = useState<EvaluationPage | null>(null);
  const [label, setLabel] = useState("전사 평가"),
    [basis, setBasis] = useState(""),
    [kind, setKind] = useState<EvaluationInput["reference_kind"]>(
      "researcher_supplied",
    );
  const [units, setUnits] = useState<GoldUnit[]>(() => [emptyUnit()]),
    [checked, setChecked] = useState(false);
  const [condition, setCondition] = useState<StudyCondition>("cloudflare"),
    [assessments, setAssessments] = useState<
      Partial<Record<StudyCondition, Assessment>>
    >({});
  const [preview, setPreview] = useState<EvaluationResult | null>(null),
    [saved, setSaved] = useState<EvaluationReport | null>(null);
  const [notice, setNotice] = useState("");
  const urls = useRef<string[]>([]);
  useEffect(
    () => () => urls.current.forEach((url) => URL.revokeObjectURL(url)),
    [],
  );
  function invalidate() {
    setPreview(null);
    setChecked(false);
    task.setError("");
  }
  function gold(next: GoldUnit[]) {
    invalidate();
    setUnits(next);
    setAssessments({});
    setNotice("기준문 변경으로 이전 판정을 초기화했습니다.");
  }
  function patchUnit(index: number, patch: Partial<GoldUnit>) {
    gold(units.map((unit, i) => (i === index ? { ...unit, ...patch } : unit)));
  }
  function changeAssessment(patch: Partial<Assessment>) {
    setPreview(null);
    setAssessments({
      ...assessments,
      [condition]: {
        ...emptyAssessment(),
        ...assessments[condition],
        ...patch,
      },
    });
  }
  function score(id: string, patch: Partial<UnitScore>) {
    const current = assessments[condition] || emptyAssessment();
    changeAssessment({
      scores: {
        ...current.scores,
        [id]: { ...emptyScore(), ...current.scores[id], ...patch },
      },
    });
  }
  const current = assessments[condition] || emptyAssessment();
  function payload(): EvaluationInput {
    if (!sources || !checked)
      throw new Error("평가 자료와 기준문 확인이 필요합니다.");
    const data = {
      ...(sources.validation_report
        ? { validation_report_id: sources.validation_report.id }
        : {}),
      source_fingerprint: sources.source_fingerprint,
      label,
      reference_basis: basis,
      reference_kind: kind,
      reference_checked: true as const,
      reference_independent: kind === "researcher_supplied",
      consent: "authorized_non_student_reference" as const,
      units,
      assessments,
    };
    return { ...data, request_id: task.id(data) };
  }
  const active = sources?.conditions[condition];
  function grade(
    id: string,
    title: string,
    value: string,
    change: (value: string) => void,
    choices: string[][] = [
      ["unscored", "미판정"],
      ["correct", "맞음"],
      ["error", "오류"],
    ],
  ) {
    return (
      <label key={id}>
        {title}
        <select
          aria-label={id}
          value={value}
          onChange={(event) => change(event.target.value)}
        >
          {choices.map(([key, text]) => (
            <option key={key} value={key}>
              {text}
            </option>
          ))}
        </select>
      </label>
    );
  }
  function loadReports(cursor = "") {
    void task.run(
      (signal) => api.evaluationReports(context, cursor, signal),
      (data) =>
        setPage((old) =>
          cursor && old
            ? { ...data, items: [...old.items, ...data.items] }
            : data,
        ),
    );
  }
  return (
    <details className="panel">
      <summary>연구 평가 보고서</summary>
      <button
        disabled={task.busy}
        onClick={() =>
          void task.run(
            (signal) => api.pipelineReports(context, "", signal),
            setValidationPage,
          )
        }
      >
        연결할 검증 보고서 불러오기
      </button>
      {validationPage && (
        <div>
          <label>
            연결할 통합 검증
            <select
              value={validationId}
              disabled={task.busy}
              onChange={(e) => {
                setValidationId(e.target.value);
                setSources(null);
                setAssessments({});
                invalidate();
              }}
            >
              <option value="">연결 안 함</option>
              {validationPage.items.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.label} · {row.created_at}
                </option>
              ))}
            </select>
          </label>
          {validationPage.next_cursor && (
            <button
              disabled={task.busy}
              onClick={() =>
                void task.run(
                  (signal) =>
                    api.pipelineReports(
                      context,
                      validationPage.next_cursor!,
                      signal,
                    ),
                  (data) =>
                    setValidationPage((old) => ({
                      ...data,
                      items: [...(old?.items || []), ...data.items],
                    })),
                )
              }
            >
              연결할 검증 더 보기
            </button>
          )}
          <p className="muted">
            선택 후 평가 자료를 불러오세요. 녹음·전사·검토 버전이 같아야
            연결됩니다.
          </p>
        </div>
      )}
      <p className="muted">
        저장 결과와 별도 기준문을 비교합니다. 원문 수정·새 전사·외부 전송 없이
        계산합니다.
      </p>
      <div className="button-row">
        <button
          disabled={task.busy}
          onClick={() =>
            void task.run(
              (signal) =>
                validationId
                  ? api.evaluationSources(context, signal, validationId)
                  : api.evaluationSources(context, signal),
              (data) => {
                setSources(data);
                setAssessments({});
                invalidate();
                setNotice(
                  "자료 버전을 불러왔습니다. 기준문은 유지하고 판정은 새로 확인하세요.",
                );
              },
            )
          }
        >
          평가 자료 불러오기
        </button>
        <button disabled={task.busy} onClick={() => loadReports()}>
          저장 보고서 불러오기
        </button>
      </div>
      {notice && <p role="status">{notice}</p>}
      {task.busy && <p role="status">처리 중…</p>}
      {task.error && (
        <p role="alert" className="error">
          {task.error}
        </p>
      )}
      {sources && (
        <>
          <p>
            {sources.mode === "mock" ? "모의 전사" : "실제 전사"} · 실행 v
            {sources.run_revision} ·{" "}
            {sources.writable ? "보고서 저장 가능" : "읽기 전용"}
          </p>
          <p className="muted">
            대상 버전 {sources.source_fingerprint.slice(0, 12)} · 편집기 초안은
            포함하지 않습니다.
          </p>
          <ul>
            {evaluationConditions.map((key) => (
              <li key={key}>
                {evaluationLabels[key]}:{" "}
                {sources.conditions[key].available
                  ? sources.conditions[key].models.join(", ")
                  : "결과 없음"}
                {key === "assisted_review" &&
                  (sources.validation_report
                    ? " · 통합 검증 근거 연결"
                    : " · 통합 다단계 증거 없음")}
              </li>
            ))}
          </ul>
          <label>
            평가 조건
            <select
              aria-label="평가 조건"
              value={condition}
              onChange={(e) => setCondition(e.target.value as StudyCondition)}
            >
              {evaluationConditions.map((key) => (
                <option key={key} value={key}>
                  {evaluationLabels[key]}
                </option>
              ))}
            </select>
          </label>
          <details>
            <summary>비교 대상 원문 보기</summary>
            <p style={{ whiteSpace: "pre-wrap" }}>
              {active?.text || "완료된 평가 자료가 없습니다."}
            </p>
          </details>
          {sources.writable && (
            <fieldset disabled={task.busy}>
              <legend>독립 기준문·연구자 판정</legend>
              <label>
                평가 이름
                <input
                  maxLength={100}
                  value={label}
                  onChange={(e) => {
                    setLabel(e.target.value);
                    setPreview(null);
                  }}
                />
              </label>
              <label>
                기준문 근거
                <input
                  maxLength={300}
                  value={basis}
                  onChange={(e) => {
                    setBasis(e.target.value);
                    invalidate();
                  }}
                />
              </label>
              <label>
                기준 종류
                <select
                  value={kind}
                  onChange={(e) => {
                    setKind(e.target.value as typeof kind);
                    invalidate();
                  }}
                >
                  <option value="researcher_supplied">독립 연구 기준문</option>
                  <option value="synthetic_example">합성 기준 예시</option>
                </select>
              </label>
              <button
                onClick={() => {
                  gold(example.map((text) => emptyUnit(text)));
                  setKind("synthetic_example");
                  setBasis("공개 합성 예시 · 녹음의 정답 전사가 아님");
                  setLabel("합성 평가 체험");
                }}
              >
                합성 기준 예시 채우기
              </button>
              <p className="muted">
                학생 자료를 입력하지 마세요. 합성 기준 예시는 기능 체험용이며
                선택 녹음의 정답이 아닙니다. 누락·과학적 주장·부정·숫자를 자동
                교정하지 않습니다.
              </p>
              {units.map((unit, index) => {
                const value = current.scores[unit.id] || emptyScore();
                const n = index + 1;
                return (
                  <fieldset key={unit.id}>
                    <legend>기준 발화 {n}</legend>
                    <label>
                      기준문 {n}
                      <textarea
                        maxLength={2000}
                        value={unit.text}
                        onChange={(e) =>
                          patchUnit(index, { text: e.target.value })
                        }
                      />
                    </label>
                    <label>
                      기준 화자 {n}
                      <input
                        maxLength={50}
                        value={unit.speaker}
                        onChange={(e) =>
                          patchUnit(index, { speaker: e.target.value })
                        }
                      />
                    </label>
                    <label>
                      검사 용어 {n} (쉼표 구분)
                      <input
                        value={unit.terms.join(",")}
                        onChange={(e) =>
                          patchUnit(index, {
                            terms: e.target.value
                              ? e.target.value.split(",").map((s) => s.trim())
                              : [],
                          })
                        }
                      />
                    </label>
                    <label>
                      <input
                        type="checkbox"
                        checked={unit.negation_check}
                        onChange={(e) =>
                          patchUnit(index, { negation_check: e.target.checked })
                        }
                      />
                      부정 검사 {n}
                    </label>
                    <label>
                      <input
                        type="checkbox"
                        checked={unit.overlap}
                        onChange={(e) =>
                          patchUnit(index, { overlap: e.target.checked })
                        }
                      />
                      겹침 검사 {n}
                    </label>
                    <button
                      disabled={units.length === 1}
                      onClick={() => gold(units.filter((_, i) => i !== index))}
                    >
                      기준 발화 {n} 제거
                    </button>
                    {active?.available && (
                      <div>
                        {grade(
                          `발화 ${n} 존재`,
                          "존재",
                          value.presence,
                          (v) =>
                            score(unit.id, {
                              presence: v as UnitScore["presence"],
                            }),
                          [
                            ["unscored", "미판정"],
                            ["present", "있음"],
                            ["missing", "누락"],
                          ],
                        )}
                        {grade(
                          `발화 ${n} 사람 검토`,
                          "사람 검토",
                          value.reviewed,
                          (v) =>
                            score(unit.id, {
                              reviewed: v as UnitScore["reviewed"],
                            }),
                          [
                            ["unscored", "미판정"],
                            ["yes", "검토함"],
                            ["no", "검토하지 않음"],
                          ],
                        )}
                        {unit.negation_check &&
                          grade(`발화 ${n} 부정`, "부정", value.negation, (v) =>
                            score(unit.id, {
                              negation: v as UnitScore["negation"],
                            }),
                          )}
                        {unit.speaker.trim() &&
                          grade(`발화 ${n} 화자`, "화자", value.speaker, (v) =>
                            score(unit.id, {
                              speaker: v as UnitScore["speaker"],
                            }),
                          )}
                        {unit.overlap &&
                          grade(`발화 ${n} 겹침`, "겹침", value.overlap, (v) =>
                            score(unit.id, {
                              overlap: v as UnitScore["overlap"],
                            }),
                          )}
                        {unit.terms.map((term, i) =>
                          grade(
                            `발화 ${n} 용어 ${i + 1}`,
                            term,
                            value.terms[i] || "unscored",
                            (v) => {
                              const terms = unit.terms.map(
                                (_, j) => value.terms[j] || "unscored",
                              );
                              terms[i] = v as UnitScore["negation"];
                              score(unit.id, { terms });
                            },
                          ),
                        )}
                      </div>
                    )}
                  </fieldset>
                );
              })}
              <button
                disabled={units.length >= 50}
                onClick={() => gold([...units, emptyUnit()])}
              >
                기준 발화 추가
              </button>
              {active?.available && (
                <fieldset>
                  <legend>{evaluationLabels[condition]} 시간</legend>
                  <p className="muted">
                    종료된 본인 측정만 연결합니다. 전처리 시각은 직접 측정한
                    전체 구간입니다.
                  </p>
                  {!sources.timing_list_complete && (
                    <p>측정 목록은 처음 100개 범위입니다.</p>
                  )}
                  {sources.timing_sessions
                    .filter((s) => s.condition === condition)
                    .map((session) => (
                      <label key={session.id}>
                        <input
                          type="checkbox"
                          checked={current.timing_sessions.some(
                            (s) => s.id === session.id,
                          )}
                          onChange={(e) =>
                            changeAssessment({
                              timing_sessions: e.target.checked
                                ? [
                                    ...current.timing_sessions,
                                    {
                                      id: session.id,
                                      revision: session.revision,
                                    },
                                  ]
                                : current.timing_sessions.filter(
                                    (s) => s.id !== session.id,
                                  ),
                            })
                          }
                        />
                        {session.finished_at} ·{" "}
                        {(session.active_ms / 1000).toFixed(1)}초
                      </label>
                    ))}
                  {(["start", "end"] as const).map((which) => {
                    const key =
                      which === "start"
                        ? "preprocessing_start"
                        : "preprocessing_end";
                    return (
                      <label key={key}>
                        전처리 {which === "start" ? "시작" : "종료"}
                        <input
                          type="datetime-local"
                          aria-label={`전처리 ${which === "start" ? "시작" : "종료"}`}
                          value={current[key] ? localTime(current[key]) : ""}
                          onChange={(e) =>
                            changeAssessment({
                              [key]: e.target.value
                                ? new Date(e.target.value).toISOString()
                                : undefined,
                            })
                          }
                        />
                      </label>
                    );
                  })}
                  <label>
                    전처리 측정 근거
                    <input
                      maxLength={160}
                      value={current.time_basis}
                      onChange={(e) =>
                        changeAssessment({ time_basis: e.target.value })
                      }
                    />
                  </label>
                </fieldset>
              )}
              <label>
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(e) => {
                    setChecked(e.target.checked);
                    setPreview(null);
                  }}
                />
                {kind === "synthetic_example"
                  ? "합성 예시 기준문임을 확인했습니다"
                  : "독립적으로 확인한 비민감 기준문이며 사용 권한이 있습니다"}
              </label>
              <button
                disabled={!checked}
                onClick={() =>
                  void task.run(
                    (signal) =>
                      api.previewEvaluation(context, payload(), signal),
                    setPreview,
                  )
                }
              >
                평가 미리보기
              </button>
              <button
                disabled={!preview || !checked}
                onClick={() =>
                  void task.run(
                    (signal) => api.saveEvaluation(context, payload(), signal),
                    (report) => {
                      setSaved(report);
                      setPreview(null);
                      setNotice("읽기 전용 보고서를 저장했습니다.");
                    },
                    true,
                  )
                }
              >
                평가 보고서 저장
              </button>
            </fieldset>
          )}
        </>
      )}
      {preview && <EvaluationResults result={preview} />}
      {page && (
        <section aria-label="저장 보고서 목록">
          <p>
            {page.items.length
              ? `${page.items.length}개 표시`
              : "저장 보고서가 없습니다."}
          </p>
          {page.items.map((row) => (
            <p key={row.id}>
              <button
                disabled={task.busy}
                onClick={() =>
                  void task.run(
                    (signal) => api.evaluationReport(context, row.id, signal),
                    setSaved,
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
              onClick={() => loadReports(page.next_cursor!)}
            >
              보고서 더 보기
            </button>
          )}
        </section>
      )}
      {saved && (
        <section aria-label="저장 보고서">
          <h3>{saved.label} · 읽기 전용</h3>
          <p>
            {saved.created_at} · {saved.report_sha256.slice(0, 12)}
          </p>
          <p>{saved.input.reference_basis}</p>
          <details>
            <summary>저장 기준문</summary>
            {saved.input.units.map((unit) => (
              <p key={unit.id}>{unit.text}</p>
            ))}
          </details>
          <EvaluationResults result={saved.result} />
          {(
            [
              "json",
              "csv",
              "zip",
              ...(saved.result.capture.validation_report
                ? ["evidence" as const]
                : []),
            ] as const
          ).map((format) => (
            <button
              key={format}
              disabled={task.busy}
              onClick={() =>
                void task.run(
                  (signal) =>
                    api.exportEvaluation(context, saved.id, format, signal),
                  (file) => {
                    if (file) urls.current.push(file.url);
                  },
                )
              }
            >
              {format === "evidence"
                ? "검증 근거 JSON"
                : `평가 ${format.toUpperCase()}`}
            </button>
          ))}
        </section>
      )}
    </details>
  );
}
function localTime(iso: string) {
  const date = new Date(iso);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
