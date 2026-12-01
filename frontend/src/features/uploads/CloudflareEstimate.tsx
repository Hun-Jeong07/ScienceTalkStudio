import { useEffect, useRef, useState } from "react";
import { api } from "../../services/api";
import type { AudioJob } from "../../types";
import type { CloudflareEstimate as Estimate } from "../../types/operations";

export default function CloudflareEstimate({
  job,
  disabled,
}: {
  job: AudioJob;
  disabled: boolean;
}) {
  const [result, setResult] = useState<Estimate | null>(null),
    [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (disabled) {
      request.current?.abort();
      setBusy(false);
      setResult(null);
    }
  }, [disabled]);
  return (
    <details>
      <summary>전사 예상량·한도</summary>
      <button
        type="button"
        className="button secondary"
        disabled={disabled || busy}
        onClick={async () => {
          const controller = new AbortController();
          request.current?.abort();
          request.current = controller;
          setBusy(true);
          setError("");
          setResult(null);
          try {
            const data = await api.cloudflareEstimate(job, controller.signal);
            if (!controller.signal.aborted) setResult(data);
          } catch (e) {
            if (!controller.signal.aborted)
              setError(e instanceof Error ? e.message : "예상량 조회 실패");
          } finally {
            if (!controller.signal.aborted) setBusy(false);
          }
        }}
      >
        예상량 확인
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {result && (
        <>
          <p>
            {result.planned_calls}조각 · 올림 합계{" "}
            {result.rounded_audio_seconds}초 · 약 {result.estimated_neurons}{" "}
            Neurons
          </p>
          <p>
            조회 당시 로컬 한도:{" "}
            {result.allowed_by_local_limits
              ? "접수 가능"
              : `차단 (${result.reason})`}{" "}
            · 실제 순청구액 미확인
          </p>
          <p className="muted">조회 {result.observed_at}</p>
          <p className="muted">
            전송하지 않고 조회한 예상량입니다. 전체 작업의 할당량을 미리
            예약하지 않으며 접수·매 조각 전송 시 다시 검사합니다. 계정의 다른
            사용량·요금제·남은 무료량은 확인하지 못합니다.
          </p>
          <p>
            참고 단가 환산 US${result.tariff_equivalent_usd} · 무료량 적용 전
            기준, 청구 예상액 아님. 확인 {result.checked_at} ·{" "}
            <a
              href={result.reference.unit_price_source}
              target="_blank"
              rel="noreferrer"
            >
              모델 기준
            </a>
          </p>
        </>
      )}
    </details>
  );
}
