import type {
  EvaluationResult,
  HumanMetric,
} from "../types/research-evaluation";
import type { StudyCondition } from "../types/study-timing";
export const evaluationLabels: Record<StudyCondition, string> = {
  cloudflare: "Cloudflare",
  google: "Google",
  openrouter: "Qwen",
  consensus: "합의 후보",
  assisted_review: "저장 검토본",
};
export const evaluationConditions = Object.keys(
  evaluationLabels,
) as StudyCondition[];
const percent = (value: number | null) =>
  value === null ? "미판정" : `${(value * 100).toFixed(2)}%`;
function human(value: HumanMetric) {
  return `${percent(value.rate)} (${value.numerator}/${value.denominator}; 미판정 ${value.unscored}/${value.eligible})`;
}
const duration = (value: number | null) =>
  value === null ? "미측정" : `${(value / 1000).toFixed(1)}초`;
export default function EvaluationResults({
  result,
}: {
  result: EvaluationResult;
}) {
  return (
    <section aria-label="평가 결과">
      <p>
        {result.mode === "mock" ? "합성 모의 결과" : "실제 저장 결과"} ·{" "}
        {result.reference_kind === "synthetic_example"
          ? "합성 기준 예시"
          : "연구자 확인 기준문"}
      </p>
      <p className="muted">
        {result.capture.validation_report
          ? "통합 검증 근거를 연결했습니다. 실제 실험 순서나 성능 개선을 증명하지는 않습니다."
          : "원문 전체 비교 · 미판정은 0%가 아닙니다. 저장 검토본에는 통합 다단계 검증 증거가 없어, 5조건 실험 완료나 성능 개선을 주장할 수 없습니다."}
      </p>
      {result.capture.validation_report && (
        <section aria-label="연결된 통합 검증 근거">
          <p>
            {result.capture.validation_report.label} ·{" "}
            {result.capture.validation_report.created_at}
          </p>
          <p>
            동일 저장 버전 · 전체{" "}
            {result.capture.validation_report.summary.total_units}구간 · 자동
            후보 {result.capture.validation_report.summary.automatic_candidates}{" "}
            · 연구자 확인{" "}
            {result.capture.validation_report.summary.human_confirmed}
          </p>
          <p className="muted">
            저장 시 근거 사본을 함께 보관합니다. 평가 ZIP에 평가·검증 JSON과
            파일별 SHA-256 목록을 담습니다.
          </p>
        </section>
      )}
      <div style={{ overflowX: "auto" }}>
        <table>
          <caption>조건별 오류·검토·시간</caption>
          <thead>
            <tr>
              <th>조건</th>
              <th>CER</th>
              <th>WER</th>
              <th>누락</th>
              <th>부정</th>
              <th>용어</th>
              <th>화자</th>
              <th>겹침</th>
              <th>사람 검토 비율</th>
              <th>검토 시간</th>
              <th>전체 전처리</th>
            </tr>
          </thead>
          <tbody>
            {evaluationConditions.map((condition) => {
              const row = result.conditions[condition];
              return (
                <tr key={condition}>
                  <th>{evaluationLabels[condition]}</th>
                  {!row.available ? (
                    <td colSpan={10}>평가 자료 없음 · {row.reason}</td>
                  ) : (
                    <>
                      {(["cer", "wer"] as const).map((name) => (
                        <td key={name}>
                          {percent(row.metrics![name].rate)} (
                          {row.metrics![name].errors}/
                          {row.metrics![name].reference_units})
                        </td>
                      ))}
                      {(
                        [
                          "omission",
                          "negation",
                          "term",
                          "speaker",
                          "overlap",
                          "human_reviewed",
                        ] as const
                      ).map((name) => (
                        <td key={name}>{human(row.human![name])}</td>
                      ))}
                      <td>{duration(row.timing!.review_active_ms)}</td>
                      <td>
                        {duration(row.timing!.preprocessing_elapsed_ms)} · 직접
                        측정
                      </td>
                    </>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted">
        CER: NFC·공백 제외 문자 / WER: NFC·공백 구분 어절. 대소문자·문장부호
        보존. 오류 수/기준 수이며 100%를 넘을 수 있습니다. 의미 오류는 연구자가
        판정한 항목만 분모에 포함합니다. 화자 평가는 발화별 판정이며 시간 기준
        DER이 아닙니다.
      </p>
    </section>
  );
}
