import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";
import type { OriginalAudioInfo, ReviewContext, Segment } from "../types";
import { api } from "../services/api";
import {
  readOriginalAudio,
  segmentRange,
  validateAudioInfo,
} from "../services/original-audio";

export interface AudioPlayback {
  playSegment: (segment: Segment) => void;
}
type Action = { kind: "full" } | { kind: "segment"; segment: Segment };
function clock(seconds: number) {
  if (!Number.isFinite(seconds)) return "--:--";
  return `${Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0")}:${(seconds % 60).toFixed(1).padStart(4, "0")}`;
}

export default forwardRef<
  AudioPlayback,
  {
    context: ReviewContext;
    info: OriginalAudioInfo;
    sourceHash: string;
    onActiveSegment: (id: string | null) => void;
  }
>(function OriginalAudio({ context, info, sourceHash, onActiveSegment }, ref) {
  const audio = useRef<HTMLAudioElement>(null);
  const alive = useRef(true);
  const url = useRef<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const loading = useRef<Promise<void> | null>(null);
  const pending = useRef<Action | null>(null);
  const boundary = useRef<{ id: string; start: number; end: number } | null>(
    null,
  );
  const finished = useRef(false);
  const sequence = useRef(0);
  const frame = useRef<number | null>(null);
  const [message, setMessage] = useState(
    "전사문을 누르면 해당 구간을 재생합니다.",
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(info.duration_seconds);

  function cancelFrame() {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    frame.current = null;
  }
  useEffect(() => {
    alive.current = true;
    const element = audio.current;
    return () => {
      alive.current = false;
      sequence.current++;
      pending.current = null;
      controller.current?.abort();
      cancelFrame();
      element?.pause();
      element?.removeAttribute("src");
      element?.load();
      if (url.current) URL.revokeObjectURL(url.current);
      url.current = null;
    };
  }, []);

  function checkBoundary() {
    const element = audio.current;
    if (!element || !alive.current) return;
    const range = boundary.current;
    if (range && element.currentTime >= range.end) {
      finished.current = true;
      boundary.current = null;
      element.pause();
      element.currentTime = range.end;
      setPosition(range.end);
      setMessage("구간 재생 완료");
      onActiveSegment(null);
      cancelFrame();
    } else setPosition(Math.floor(element.currentTime * 10) / 10);
  }
  function tick() {
    checkBoundary();
    if (audio.current && !audio.current.paused && alive.current)
      frame.current = requestAnimationFrame(tick);
  }
  function runPending() {
    const element = audio.current,
      action = pending.current;
    if (!element || !action || element.readyState < 1 || !alive.current) return;
    pending.current = null;
    const request = sequence.current;
    const range =
      action.kind === "segment"
        ? segmentRange(action.segment, element.duration)
        : null;
    if (action.kind === "segment" && !range) {
      boundary.current = null;
      element.pause();
      onActiveSegment(null);
      setError(
        "이 발화의 시간 범위를 확인하세요. 원본 재생은 사용할 수 있습니다.",
      );
      return;
    }
    finished.current = false;
    boundary.current =
      action.kind === "segment" && range
        ? { ...range, id: action.segment.id }
        : null;
    element.currentTime = range?.start || 0;
    setPosition(element.currentTime);
    setError("");
    try {
      const play = element.play();
      void Promise.resolve(play).catch(() => {
        if (alive.current && request === sequence.current) {
          onActiveSegment(null);
          setError(
            "재생을 시작하지 못했습니다. 음성 재생 버튼이나 전사문을 다시 눌러주세요.",
          );
        }
      });
    } catch {
      onActiveSegment(null);
      setError("브라우저에서 이 음성을 재생할 수 없습니다.");
    }
  }
  async function ensureAudio() {
    if (!alive.current) return;
    if (url.current) return;
    if (loading.current) {
      if (controller.current?.signal.aborted) {
        try {
          await loading.current;
        } catch {
          /* 중단된 요청 정리 대기 */
        }
        return ensureAudio();
      }
      return loading.current;
    }
    validateAudioInfo(info, sourceHash);
    const transfer = new AbortController();
    controller.current = transfer;
    const timeout = window.setTimeout(() => transfer.abort("timeout"), 60000);
    setBusy(true);
    setMessage("원본 음성 불러오는 중…");
    const promise = (async () => {
      const response = await api.originalAudio(context, transfer.signal);
      const blob = await readOriginalAudio(
        response,
        info,
        sourceHash,
        transfer.signal,
      );
      if (!alive.current || transfer.signal.aborted) return;
      const blobUrl = URL.createObjectURL(blob);
      url.current = blobUrl;
      if (audio.current) {
        audio.current.src = blobUrl;
        audio.current.load();
      }
    })();
    loading.current = promise;
    try {
      await promise;
    } finally {
      clearTimeout(timeout);
      if (controller.current === transfer) {
        controller.current = null;
        loading.current = null;
        if (alive.current) setBusy(false);
      }
    }
  }
  function start(action: Action) {
    sequence.current++;
    pending.current = action;
    setError("");
    const request = sequence.current;
    if (
      action.kind === "segment" &&
      !segmentRange(action.segment, info.duration_seconds)
    ) {
      pending.current = null;
      boundary.current = null;
      audio.current?.pause();
      onActiveSegment(null);
      setError("시간 정보가 없는 발화입니다. 원본 재생을 이용하세요.");
      return;
    }
    void ensureAudio()
      .then(runPending)
      .catch((e) => {
        if (!alive.current || request !== sequence.current) return;
        pending.current = null;
        setMessage("원본 음성 재생 대기");
        setError(
          e instanceof Error ? e.message : "원본 음성을 불러오지 못했습니다.",
        );
      });
  }
  function mediaError() {
    pending.current = null;
    boundary.current = null;
    finished.current = true;
    audio.current?.pause();
    onActiveSegment(null);
    setReady(false);
    if (url.current) URL.revokeObjectURL(url.current);
    url.current = null;
    audio.current?.removeAttribute("src");
    setMessage("원본 음성 재생 대기");
    setError("브라우저에서 원본 음성을 읽을 수 없습니다.");
    cancelFrame();
  }
  function stop() {
    sequence.current++;
    pending.current = null;
    boundary.current = null;
    finished.current = true;
    controller.current?.abort();
    cancelFrame();
    audio.current?.pause();
    if (audio.current && url.current) audio.current.currentTime = 0;
    setPosition(0);
    setMessage("정지됨");
    setError("");
    onActiveSegment(null);
  }
  useImperativeHandle(ref, () => ({
    playSegment: (segment) => start({ kind: "segment", segment }),
  }));
  return (
    <section
      className="original-audio settings-card"
      aria-label="원본 음성 재생"
    >
      <div className="original-audio-heading">
        <strong>원본 음성</strong>
        <button
          className="button secondary"
          disabled={busy}
          onClick={() => start({ kind: "full" })}
        >
          처음부터 재생
        </button>
        <button
          className="button secondary"
          disabled={!ready && !busy}
          onClick={stop}
        >
          정지
        </button>
        <output aria-label="재생 위치">
          {clock(position)} / {clock(duration)}
        </output>
      </div>
      <audio
        ref={audio}
        controls
        preload="none"
        aria-label="원본 음성 플레이어"
        onLoadedMetadata={() => {
          if (audio.current) {
            if (
              !Number.isFinite(audio.current.duration) ||
              audio.current.duration <= 0
            ) {
              mediaError();
              return;
            }
            setDuration(audio.current.duration);
            setReady(true);
            setMessage("원본 음성 준비됨");
            runPending();
          }
        }}
        onTimeUpdate={checkBoundary}
        onPlay={() => {
          finished.current = false;
          onActiveSegment(boundary.current?.id || null);
          setMessage(boundary.current ? "구간 재생 중" : "원본 재생 중");
          cancelFrame();
          frame.current = requestAnimationFrame(tick);
        }}
        onPause={() => {
          cancelFrame();
          if (!finished.current && audio.current?.paused) {
            setMessage("일시 정지");
            onActiveSegment(null);
          }
        }}
        onSeeking={() => {
          const range = boundary.current,
            current = audio.current?.currentTime;
          if (
            range &&
            current !== undefined &&
            (current < range.start || current > range.end)
          ) {
            boundary.current = null;
            onActiveSegment(null);
          }
        }}
        onEnded={() => {
          finished.current = true;
          boundary.current = null;
          onActiveSegment(null);
          setMessage("재생 완료");
          cancelFrame();
        }}
        onError={mediaError}
      />
      <p role="status">{message}</p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
});
