import { useId } from "react";
import { inputSeconds, type TimeRange } from "../services/audio-timeline";

export default function ABRepeatControls({
  a,
  b,
  duration,
  position,
  range,
  active,
  onChange,
  onToggle,
  onClear,
  selectedRange,
}: {
  a: string;
  b: string;
  duration: number;
  position: () => number;
  range: TimeRange | null;
  active: boolean;
  onChange: (a: string, b: string) => void;
  onToggle: () => void;
  onClear: () => void;
  selectedRange: TimeRange | null;
}) {
  const id = useId();
  const valid = !!range;
  const invalid = !!a && !!b && !valid;
  const point = inputSeconds;
  return (
    <div className="ab-repeat-controls" role="group" aria-label="A/B 구간 지정">
      <div className="ab-time-fields">
        <label>
          A 시작(초)
          <input
            type="number"
            inputMode="decimal"
            min="0"
            max={duration}
            step="0.001"
            value={a}
            aria-invalid={invalid}
            aria-describedby={invalid ? id : undefined}
            onChange={(e) => onChange(e.target.value, b)}
          />
        </label>
        <button
          className="button secondary"
          onClick={() => onChange(point(position()), b)}
        >
          현재 위치를 A로
        </button>
        <label>
          B 끝(초)
          <input
            type="number"
            inputMode="decimal"
            min="0"
            max={duration}
            step="0.001"
            value={b}
            aria-invalid={invalid}
            aria-describedby={invalid ? id : undefined}
            onChange={(e) => onChange(a, e.target.value)}
          />
        </label>
        <button
          className="button secondary"
          onClick={() => onChange(a, point(position()))}
        >
          현재 위치를 B로
        </button>
      </div>
      <div className="ab-actions">
        <button
          className="button primary"
          aria-pressed={active}
          disabled={!valid}
          onClick={onToggle}
        >
          {active ? "A/B 반복 끄기" : "A/B 반복"}
        </button>
        <button
          className="button secondary"
          disabled={!selectedRange}
          onClick={() =>
            selectedRange &&
            onChange(point(selectedRange.start), point(selectedRange.end))
          }
        >
          선택 발화 사용
        </button>
        <button
          className="button text-button"
          disabled={!a && !b}
          onClick={onClear}
        >
          A/B 지우기
        </button>
      </div>
      {invalid && (
        <p id={id} role="status" className="error">
          A는 0초 이상, B는 음성 길이 이내이며 간격은 0.1초 이상이어야 합니다.
        </p>
      )}
    </div>
  );
}
