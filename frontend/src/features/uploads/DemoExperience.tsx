import { useEffect, useRef, useState } from "react";
import { startDemo } from "../../services/demo-experience";
import type { AudioJob, ReviewContext } from "../../types";

export default function DemoExperience({
  projectId,
  uid,
  onJob,
  onOpenReview,
}: {
  projectId: string;
  uid: string;
  onJob: (job: AudioJob) => void;
  onOpenReview: (context: ReviewContext) => void;
}) {
  const current = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => () => current.current?.abort(), [projectId, uid]);

  async function open() {
    if (current.current) return;
    const controller = new AbortController();
    current.current = controller;
    setBusy(true);
    setError("");
    try {
      const context = await startDemo(
        projectId,
        uid,
        controller.signal,
        (status, job) => {
          if (!controller.signal.aborted) {
            setMessage(status);
            if (job) onJob(job);
          }
        },
      );
      if (!controller.signal.aborted) onOpenReview(context);
    } catch (e) {
      if (!controller.signal.aborted) {
        setError(e instanceof Error ? e.message : "체험을 준비할 수 없습니다.");
        setMessage("");
      }
    } finally {
      if (current.current === controller) {
        current.current = null;
        if (!controller.signal.aborted) setBusy(false);
      }
    }
  }
  return (
    <div className="settings-card demo-experience">
      <div>
        <strong>먼저 체험해 보세요</strong>
        <p className="muted">
          36초 안내음·합성 전사문으로 비교, 편집, 저장, 내보내기를 체험합니다.
          실제 음성 인식은 실행하지 않습니다.
        </p>
        <small className="muted">
          이 프로젝트에 저장됩니다. 다시 열면 이전 수정 내용이 유지됩니다.
        </small>
      </div>
      <button
        className="button primary"
        disabled={busy}
        onClick={() => void open()}
      >
        체험 시작·이어서 열기
      </button>
      {busy && (
        <button
          className="button secondary"
          onClick={() => {
            current.current?.abort();
            current.current = null;
            setBusy(false);
            setMessage("대기를 멈췄습니다. 다시 열면 이어집니다.");
          }}
        >
          대기 중지
        </button>
      )}
      {message && <p role="status">{message}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </div>
  );
}
