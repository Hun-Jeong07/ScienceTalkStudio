import { useState } from "react";
import type { Segment, StructureAction } from "../types";

export default function SegmentStructureControls({
  segment,
  next,
  disabled,
  cursorOffset,
  position,
  onExecute,
}: {
  segment: Segment;
  next?: Segment;
  disabled: boolean;
  cursorOffset: () => number | null;
  position: () => number | null;
  onExecute: (action: StructureAction) => Promise<void>;
}) {
  const [offset, setOffset] = useState("");
  const [splitTime, setSplitTime] = useState("");
  const [separator, setSeparator] = useState<"" | " " | "\n">(" ");
  const [speaker, setSpeaker] = useState(segment.speaker);
  const chars = Array.from(segment.text);
  const cut = Number(offset);
  const splitTextValid =
    Number.isInteger(cut) &&
    cut > 0 &&
    cut < chars.length &&
    !!chars.slice(0, cut).join("").trim() &&
    !!chars.slice(cut).join("").trim();
  const timed =
    segment.start_ms !== null &&
    segment.end_ms !== null &&
    segment.end_ms > segment.start_ms;
  const ms = Math.round(Number(splitTime) * 1000);
  const splitTimeValid =
    !timed ||
    (splitTime !== "" &&
      Number.isFinite(ms) &&
      ms > segment.start_ms! &&
      ms < segment.end_ms!);
  const [message, setMessage] = useState("");
  async function execute(action: StructureAction) {
    setMessage("");
    try {
      await onExecute(action);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "변경하지 못했습니다.");
    }
  }
  return (
    <details className="segment-structure">
      <summary>분할·병합</summary>
      <p className="muted">
        저장한 발화를 기준으로 변경합니다. 새 발화는 검토 전으로 표시됩니다.
      </p>
      <fieldset disabled={disabled}>
        <legend>발화 분할</legend>
        <label className="field">
          분할 문자 위치
          <input
            type="number"
            min="1"
            max={Math.max(1, chars.length - 1)}
            step="1"
            value={offset}
            onChange={(e) => setOffset(e.target.value)}
          />
        </label>
        <button
          className="button text-button"
          type="button"
          onClick={() => {
            const at = cursorOffset();
            if (at !== null) setOffset(String(at));
          }}
        >
          전사문 커서 위치 사용
        </button>
        {timed ? (
          <>
            <label className="field">
              분할 시각(초)
              <input
                type="number"
                min={segment.start_ms! / 1000}
                max={segment.end_ms! / 1000}
                step="0.001"
                value={splitTime}
                onChange={(e) => setSplitTime(e.target.value)}
              />
            </label>
            <button
              className="button text-button"
              type="button"
              onClick={() => {
                const at = position();
                if (at !== null)
                  setSplitTime(String(Math.round(at * 1000) / 1000));
              }}
            >
              현재 재생 위치 사용
            </button>
          </>
        ) : (
          <p>시간 미상으로 나눕니다.</p>
        )}
        {splitTextValid && (
          <div className="structure-preview" aria-label="분할 미리보기">
            <pre>{chars.slice(0, cut).join("")}</pre>
            <pre>{chars.slice(cut).join("")}</pre>
          </div>
        )}
        <button
          className="button secondary"
          type="button"
          disabled={disabled || !splitTextValid || !splitTimeValid}
          onClick={() =>
            void execute({
              kind: "split",
              text_offset: cut,
              split_ms: timed ? ms : null,
            })
          }
        >
          두 발화로 분할
        </button>
      </fieldset>
      <fieldset disabled={disabled || !next}>
        <legend>다음 발화와 병합</legend>
        {next ? (
          <>
            <p className="muted">
              다음 발화: {next.speaker} · {next.text}
            </p>
            <label className="field">
              병합 후 화자
              <input
                maxLength={30}
                value={speaker}
                onChange={(e) => setSpeaker(e.target.value)}
              />
            </label>
            <label className="field">
              연결 문자
              <select
                value={separator}
                onChange={(e) =>
                  setSeparator(e.target.value as typeof separator)
                }
              >
                <option value=" ">공백</option>
                <option value="">없음</option>
                <option value={"\n"}>줄바꿈</option>
              </select>
            </label>
            <div className="structure-preview" aria-label="병합 미리보기">
              <pre>{segment.text + separator + next.text}</pre>
            </div>
            <button
              className="button secondary"
              type="button"
              disabled={
                disabled ||
                !speaker.trim() ||
                (segment.text + separator + next.text).length > 5000
              }
              onClick={() =>
                void execute({ kind: "merge", separator, speaker })
              }
            >
              다음 발화와 병합
            </button>
          </>
        ) : (
          <p>다음 발화가 없습니다.</p>
        )}
      </fieldset>
      {disabled && (
        <p className="muted">
          저장 완료 후 변경할 수 있습니다. 공유 자료는 읽기 전용입니다.
        </p>
      )}
      {message && (
        <p role="alert" className="error">
          {message}
        </p>
      )}
    </details>
  );
}
