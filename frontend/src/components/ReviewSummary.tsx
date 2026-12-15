import type { Segment } from "../types";
import { reviewMetrics } from "../services/review-metrics";
const percent = (value: number | null) =>
  value === null ? "—" : `${(value * 100).toFixed(1)}%`;
const seconds = (value: number) => `${(value / 1000).toFixed(1)}초`;
export default function ReviewSummary({
  segments,
  durationSeconds,
}: {
  segments: Segment[];
  durationSeconds?: number;
}) {
  const m = reviewMetrics(segments, durationSeconds);
  return (
    <>
      <div className="review-progress">
        <span>
          연구자 확인{" "}
          <strong>
            {m.statuses.REVIEWED}/{m.segment_count}
          </strong>
        </span>
        <progress
          aria-label="연구자 확인율"
          value={m.statuses.REVIEWED}
          max={Math.max(m.segment_count, 1)}
        />
        <span>{Math.round((m.reviewed_fraction || 0) * 100)}%</span>
      </div>
      <details className="settings-card review-summary">
        <summary>검토 현황 자세히</summary>
        <dl>
          <dt>발화 수 기준 확인율</dt>
          <dd>
            {percent(m.reviewed_fraction)} · 확인 {m.statuses.REVIEWED} / 활성{" "}
            {m.segment_count}발화
          </dd>
          <dt>검토 전 · 미해결</dt>
          <dd>
            {m.statuses.NEEDS_REVIEW} · {m.statuses.UNRESOLVED}발화
          </dd>
          <dt>빈 텍스트 · 직접 추가</dt>
          <dd>
            {m.empty_text_count} · {m.manually_added_count}발화
          </dd>
          <dt>원문과 다른 텍스트</dt>
          <dd>{m.text_changed_count}발화</dd>
          <dt>화자 확인 · 우선순위별 확인</dt>
          <dd>
            {m.speaker_confirmed_count}개 발화 · 높음 {m.reviewed_by_priority.high}/{m.priority_counts.high} · 보통 {m.reviewed_by_priority.normal}/{m.priority_counts.normal} · 낮음 {m.reviewed_by_priority.low}/{m.priority_counts.low}
          </dd>
          <dt>확인 완료 발화가 덮는 음성 범위</dt>
          <dd>
            {percent(m.time.reviewed_coverage_fraction)} ·{" "}
            {seconds(m.time.reviewed_covered_ms)} /{" "}
            {m.time.recording_ms === null
              ? "원본 길이 미상"
              : seconds(m.time.recording_ms)}
          </dd>
          <dt>비어 있지 않은 전사문의 시간 범위</dt>
          <dd>{seconds(m.time.transcript_covered_ms)}</dd>
          <dt>둘 이상 발화의 시간 겹침</dt>
          <dd>{seconds(m.time.overlap_ms)}</dd>
          <dt>시각 미상/범위 오류 · 조각 단위 시각</dt>
          <dd>
            {m.time.unknown_or_invalid_time_count} · {m.time.coarse_timed_count}
            발화
          </dd>
        </dl>
        <p className="muted">
          현재 저장된 활성 발화 기준입니다. 시간 범위는 겹침을 중복 계산하지
          않고 빈 텍스트를 제외합니다. 원본 전체 길이는 무음도 포함하며, 음성
          범위 비율은 전사 정확도나 자동 검증 통과율이 아닙니다.
        </p>
      </details>
    </>
  );
}
