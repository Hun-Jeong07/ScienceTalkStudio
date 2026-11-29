import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";
import type { OriginalAudioInfo, ReviewContext, Segment } from "../types";
import { api } from "../services/api";
import AudioWaveform from "./AudioWaveform";
import ABRepeatControls from "./ABRepeatControls";
import { abRange, type TimeRange } from "../services/audio-timeline";
import {
  currentSegment,
  transcriptTimeline,
  type PlaybackCursor,
} from "../services/transcript-timeline";
import {
  readOriginalAudio,
  segmentRange,
  validateAudioInfo,
} from "../services/original-audio";

export interface AudioPlayback {
  playSegment: (segment: Segment) => void;
  playRange: (range: { start_ms: number; end_ms: number }) => void;
  stop: () => void;
  position: () => number | null;
}
type Action =
  | { kind: "full" }
  | { kind: "segment"; segment: Pick<Segment, "id" | "start_ms" | "end_ms"> }
  | { kind: "ab"; range: TimeRange }
  | { kind: "seek"; seconds: number; resume: boolean };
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
    selectedSegment?: Segment;
    segments: Segment[];
    onPlaybackChange: (cursor: PlaybackCursor) => void;
  }
>(function OriginalAudio(
  { context, info, sourceHash, selectedSegment, segments, onPlaybackChange },
  ref,
) {
  const audio = useRef<HTMLAudioElement>(null);
  const alive = useRef(true);
  const url = useRef<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const loading = useRef<Promise<void> | null>(null);
  const pending = useRef<Action | null>(null);
  const boundary = useRef<{
    id: string | null;
    kind: "segment" | "ab";
    start: number;
    end: number;
  } | null>(null);
  const finished = useRef(false);
  const sequence = useRef(0);
  const frame = useRef<number | null>(null);
  const stopped = useRef(true);
  const timeline = useMemo(() => transcriptTimeline(segments), [segments]);
  const liveTimeline = useRef(timeline);
  const published = useRef<PlaybackCursor>({ segmentId: null, playing: false });
  function publishPlayback() {
    const element = audio.current;
    if (!alive.current || !element) return;
    const next = {
      segmentId: stopped.current
        ? null
        : currentSegment(liveTimeline.current, element.currentTime),
      playing: !stopped.current && !element.paused && !element.ended,
    };
    if (
      next.segmentId !== published.current.segmentId ||
      next.playing !== published.current.playing
    ) {
      published.current = next;
      onPlaybackChange(next);
    }
  }
  useEffect(() => {
    liveTimeline.current = timeline;
    publishPlayback();
  }, [timeline]);
  type RepeatMode = "segment" | "ab" | null;
  const repeating = useRef<RepeatMode>(null);
  const [repeatMode, setRepeatMode] = useState<RepeatMode>(null);
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [message, setMessage] = useState(
    "전사문을 누르면 해당 구간을 재생합니다.",
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(info.duration_seconds);
  const [speed, setSpeed] = useState(1);
  const selectedRange = selectedSegment
    ? segmentRange(selectedSegment, duration)
    : null;
  const customRange = abRange(a, b, Math.min(duration, info.duration_seconds));

  function changeRepeat(value: RepeatMode) {
    repeating.current = value;
    setRepeatMode(value);
  }
  function playbackMessage() {
    if (boundary.current?.kind === "ab")
      return repeating.current ? "A/B 반복 중" : "A/B 구간 재생 중";
    return boundary.current
      ? repeating.current
        ? "구간 반복 중"
        : "구간 재생 중"
      : "원본 재생 중";
  }
  function updateAB(start: string, end: string) {
    // An edited or cleared range must never leave the previous A/B loop running.
    if (
      repeating.current === "ab" ||
      boundary.current?.kind === "ab" ||
      pending.current?.kind === "ab"
    ) {
      sequence.current++;
      pending.current = null;
      boundary.current = null;
      changeRepeat(null);
      finished.current = true;
      audio.current?.pause();
      publishPlayback();
      setMessage("A/B 구간 변경됨");
      cancelFrame();
    }
    setA(start);
    setB(end);
  }
  function playElement(element: HTMLAudioElement) {
    const request = sequence.current;
    try {
      void Promise.resolve(element.play()).catch(() => {
        if (alive.current && request === sequence.current) {
          element.pause();
          publishPlayback();
          setError(
            "재생을 시작하지 못했습니다. 음성 재생 버튼이나 전사문을 다시 눌러주세요.",
          );
        }
      });
    } catch {
      publishPlayback();
      setError("브라우저에서 이 음성을 재생할 수 없습니다.");
    }
  }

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
      if (repeating.current) {
        element.currentTime = range.start;
        setPosition(range.start);
        setMessage(playbackMessage());
        publishPlayback();
        if (element.paused) playElement(element);
        return;
      }
      finished.current = true;
      boundary.current = null;
      element.pause();
      element.currentTime = range.end;
      setPosition(range.end);
      setMessage(range.kind === "ab" ? "A/B 구간 재생 완료" : "구간 재생 완료");
      publishPlayback();
      cancelFrame();
    } else {
      setPosition(Math.floor(element.currentTime * 10) / 10);
      publishPlayback();
    }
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
    const range =
      action.kind === "segment"
        ? segmentRange(action.segment, element.duration)
        : action.kind === "ab"
          ? abRange(
              String(action.range.start),
              String(Math.min(action.range.end, element.duration)),
              element.duration,
            )
          : null;
    if ((action.kind === "segment" || action.kind === "ab") && !range) {
      changeRepeat(null);
      boundary.current = null;
      element.pause();
      publishPlayback();
      setError("재생 범위를 확인하세요. 원본 재생은 사용할 수 있습니다.");
      return;
    }
    finished.current = false;
    stopped.current = false;
    boundary.current =
      (action.kind === "segment" || action.kind === "ab") && range
        ? {
            ...range,
            kind: action.kind,
            id: action.kind === "segment" ? action.segment.id : null,
          }
        : null;
    element.currentTime =
      action.kind === "seek"
        ? Math.max(0, Math.min(action.seconds, element.duration))
        : range?.start || 0;
    setPosition(element.currentTime);
    setError("");
    if (action.kind === "seek" && !action.resume) {
      element.pause();
      publishPlayback();
      setMessage("재생 위치 이동");
    } else {
      publishPlayback();
      setMessage(playbackMessage());
      playElement(element);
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
    if (action.kind === "ab") changeRepeat("ab");
    else if (action.kind !== "segment" || repeating.current === "ab")
      changeRepeat(null);
    sequence.current++;
    pending.current = action;
    setError("");
    const request = sequence.current;
    if (
      action.kind === "segment" &&
      !segmentRange(action.segment, info.duration_seconds)
    ) {
      changeRepeat(null);
      pending.current = null;
      boundary.current = null;
      audio.current?.pause();
      publishPlayback();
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
    stopped.current = true;
    changeRepeat(null);
    pending.current = null;
    boundary.current = null;
    finished.current = true;
    audio.current?.pause();
    publishPlayback();
    setReady(false);
    if (url.current) URL.revokeObjectURL(url.current);
    url.current = null;
    audio.current?.removeAttribute("src");
    setMessage("원본 음성 재생 대기");
    setError("브라우저에서 원본 음성을 읽을 수 없습니다.");
    cancelFrame();
  }
  function stop() {
    stopped.current = true;
    changeRepeat(null);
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
    publishPlayback();
  }
  useImperativeHandle(ref, () => ({
    playSegment: (segment) => start({ kind: "segment", segment }),
    playRange: (range) => {
      changeRepeat(null);
      start({ kind: "segment", segment: { id: "audio-coverage", ...range } });
    },
    stop,
    position: () => audio.current?.currentTime ?? null,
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
        <label className="repeat-control">
          <input
            type="checkbox"
            checked={repeatMode === "segment"}
            disabled={!selectedRange}
            onChange={(event) => {
              changeRepeat(event.target.checked ? "segment" : null);
              if (event.target.checked && selectedSegment)
                start({ kind: "segment", segment: selectedSegment });
              else if (
                boundary.current &&
                audio.current &&
                !audio.current.paused
              )
                setMessage("구간 재생 중");
            }}
          />
          구간 반복
        </label>
      </div>
      <div className="audio-transport">
        <button
          className="button secondary"
          disabled={busy}
          onClick={() =>
            start({
              kind: "seek",
              seconds: (audio.current?.currentTime || 0) - 5,
              resume: !!audio.current && !audio.current.paused,
            })
          }
        >
          5초 뒤로
        </button>
        <button
          className="button secondary"
          disabled={busy}
          onClick={() =>
            start({
              kind: "seek",
              seconds: (audio.current?.currentTime || 0) + 5,
              resume: !!audio.current && !audio.current.paused,
            })
          }
        >
          5초 앞으로
        </button>
        <label>
          재생 속도{" "}
          <select
            aria-label="재생 속도"
            value={speed}
            onChange={(event) => {
              const next = Number(event.target.value);
              setSpeed(next);
              if (audio.current) audio.current.playbackRate = next;
            }}
          >
            {[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map((rate) => (
              <option value={rate} key={rate}>
                {rate}×
              </option>
            ))}
          </select>
        </label>
      </div>
      <AudioWaveform
        context={context}
        sourceHash={sourceHash}
        duration={info.duration_seconds}
        position={position}
        selection={selectedRange}
        abSelection={customRange}
        selectionLimit={Math.min(duration, info.duration_seconds)}
        onABEditStart={() => updateAB(a, b)}
        onABChange={(range) =>
          updateAB(range.start.toFixed(3), range.end.toFixed(3))
        }
        onSeek={(seconds) =>
          start({
            kind: "seek",
            seconds,
            resume: !!audio.current && !audio.current.paused,
          })
        }
      />
      <ABRepeatControls
        a={a}
        b={b}
        duration={duration}
        position={() => audio.current?.currentTime ?? position}
        range={customRange}
        selectedRange={selectedRange}
        active={repeatMode === "ab"}
        onChange={updateAB}
        onClear={() => updateAB("", "")}
        onToggle={() => {
          if (repeatMode === "ab") {
            changeRepeat(null);
            if (audio.current && !audio.current.paused)
              setMessage(playbackMessage());
          } else if (customRange) start({ kind: "ab", range: customRange });
        }}
      />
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
            audio.current.playbackRate = speed;
            setReady(true);
            setMessage("원본 음성 준비됨");
            runPending();
          }
        }}
        onTimeUpdate={checkBoundary}
        onPlay={() => {
          if (!alive.current || !audio.current || audio.current.paused) return;
          finished.current = false;
          stopped.current = false;
          publishPlayback();
          setMessage(playbackMessage());
          cancelFrame();
          frame.current = requestAnimationFrame(tick);
        }}
        onPause={() => {
          cancelFrame();
          if (!finished.current && audio.current?.paused) {
            setMessage("일시 정지");
          }
          publishPlayback();
        }}
        onSeeking={() => {
          if (url.current && audio.current && audio.current.currentTime !== 0)
            stopped.current = false;
          const range = boundary.current,
            current = audio.current?.currentTime;
          if (
            range &&
            current !== undefined &&
            (current < range.start || current > range.end)
          ) {
            boundary.current = null;
            changeRepeat(null);
            setMessage(audio.current?.paused ? "일시 정지" : "원본 재생 중");
          }
          publishPlayback();
        }}
        onSeeked={publishPlayback}
        onEnded={() => {
          if (repeating.current && boundary.current && audio.current) {
            audio.current.currentTime = boundary.current.start;
            setPosition(boundary.current.start);
            publishPlayback();
            playElement(audio.current);
            return;
          }
          finished.current = true;
          stopped.current = true;
          boundary.current = null;
          publishPlayback();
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
