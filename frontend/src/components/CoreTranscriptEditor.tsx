import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import { segmentRange, validateAudioInfo } from "../services/original-audio";
import type { ReviewContext, Segment, SegmentDraft, Transcript } from "../types";

const agreementLabel: Record<Segment["agreement"], string> = {
  AGREED: "3개 모델 일치",
  PARTIAL_AGREEMENT: "2개 모델 일치",
  DISAGREEMENT: "모두 다름",
  SINGLE_PROVIDER: "단일 결과",
  HUMAN_ADDED: "직접 작성",
};

function clock(milliseconds: number | null) {
  if (milliseconds === null) return "시각 없음";
  const seconds = Math.floor(milliseconds / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

export default function CoreTranscriptEditor({
  transcript,
  setTranscript,
  context,
  onClose,
}: {
  transcript: Transcript;
  setTranscript: (value: Transcript) => void;
  context: ReviewContext;
  onClose: () => void;
}) {
  const [selectedId, setSelectedId] = useState(transcript.segments[0]?.id || "");
  const selected = transcript.segments.find((segment) => segment.id === selectedId) || null;
  const [draft, setDraft] = useState<SegmentDraft | null>(null);
  const [speakerEdit, setSpeakerEdit] = useState(false);
  const [speakerName, setSpeakerName] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [audioUrl, setAudioUrl] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const audioLoad = useRef<Promise<string> | null>(null);
  const audioLoadController = useRef<AbortController | null>(null);
  const stopAt = useRef<number | null>(null);

  useEffect(() => {
    const element = audioRef.current;
    return () => {
      audioLoadController.current?.abort();
      audioLoadController.current = null;
      audioLoad.current = null;
      stopAt.current = null;
      if (!element) return;
      element.pause();
      element.removeAttribute("src");
      element.load();
    };
  }, []);

  useEffect(() => {
    if (!selected) {
      setDraft(null);
      return;
    }
    setDraft({
      revision: selected.revision,
      text: selected.text,
      speaker: selected.speaker,
      status: selected.status,
    });
    setSpeakerName(selected.speaker);
    setSpeakerEdit(false);
  }, [selected?.id, selected?.revision]);

  async function ensureAudio() {
    if (audioUrl) return audioUrl;
    if (!transcript.audio || !transcript.source)
      throw new Error("원본 음성 정보를 확인할 수 없습니다.");
    validateAudioInfo(
      transcript.audio,
      transcript.source.source_sha256,
    );
    if (!audioLoad.current) {
      const controller = new AbortController();
      audioLoadController.current = controller;
      const loading = api
        .originalAudio(context, controller.signal)
        .then((url) => {
          controller.signal.throwIfAborted();
          setAudioUrl(url);
          return url;
        })
        .catch((cause) => {
          audioLoad.current = null;
          throw cause;
        })
        .finally(() => {
          if (audioLoadController.current === controller)
            audioLoadController.current = null;
        });
      audioLoad.current = loading;
    }
    return audioLoad.current;
  }

  async function playSegment(segment: Segment) {
    setSelectedId(segment.id);
    setError("");
    try {
      const url = await ensureAudio();
      const audio = audioRef.current;
      const range = transcript.audio ? segmentRange(segment, transcript.audio.duration_seconds) : null;
      if (!audio || !range) throw new Error("이 발화에는 재생 가능한 구간 시각이 없습니다.");
      if (audio.src !== url) audio.src = url;
      audio.currentTime = range.start;
      stopAt.current = range.end;
      await audio.play();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "음성을 재생하지 못했습니다.");
    }
  }

  function replaceSegment(next: Segment) {
    setTranscript({
      ...transcript,
      segments: transcript.segments.map((segment) => segment.id === next.id ? next : segment),
    });
  }

  async function saveDraft(nextDraft = draft) {
    if (!selected || !nextDraft) throw new Error("저장할 발화를 선택하세요.");
    const saved = await api.saveRunSegment(context, selected.id, nextDraft, crypto.randomUUID());
    replaceSegment(saved);
    setDraft({
      revision: saved.revision,
      text: saved.text,
      speaker: saved.speaker,
      status: saved.status,
    });
    return saved;
  }

  async function save() {
    if (!draft) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await saveDraft(draft);
      setMessage("저장했습니다.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "저장하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  async function splitAt(offset: number) {
    if (!selected || !draft || busy) return;
    if (!draft.text.slice(0, offset).trim() || !draft.text.slice(offset).trim()) {
      setError("두 문장이 모두 남도록 문장 사이에서 Enter를 누르세요.");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    try {
      let current = selected;
      if (draft.text !== selected.text || draft.speaker !== selected.speaker || draft.status !== selected.status)
        current = await saveDraft(draft);
      const duration = current.start_ms !== null && current.end_ms !== null
        ? current.end_ms - current.start_ms
        : null;
      const splitMs = duration === null || current.start_ms === null
        ? null
        : Math.round(current.start_ms + duration * (offset / draft.text.length));
      const result = await api.splitSegment(context, {
        request_id: crypto.randomUUID(),
        structure_revision: transcript.structure_revision || 0,
        segment_id: current.id,
        revision: current.revision,
        text_offset: offset,
        split_ms: splitMs,
      });
      setTranscript(result.transcript);
      setSelectedId(result.selected_segment_id);
      setMessage("Enter 위치에서 두 발화로 나눴습니다.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "발화를 나누지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  async function renameSpeaker() {
    if (!selected || !speakerName.trim() || busy) return;
    const revisions = Object.fromEntries(
      transcript.segments
        .filter((segment) => segment.speaker === selected.speaker)
        .map((segment) => [segment.id, segment.revision]),
    );
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const next = await api.renameRunSpeaker(context, {
        request_id: crypto.randomUUID(),
        from_speaker: selected.speaker,
        to_speaker: speakerName.trim(),
        segment_revisions: revisions,
      });
      setTranscript(next);
      setSpeakerEdit(false);
      setMessage(`같은 화자의 발화 ${Object.keys(revisions).length}개 이름을 바꿨습니다.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "화자 이름을 바꾸지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="core-editor">
      <div className="core-editor-header">
        <div>
          <h1>{transcript.title}</h1>
          <p>발화를 눌러 듣고, 세 모델 결과 중 하나를 선택하거나 직접 수정하세요.</p>
        </div>
        <button className="button secondary" onClick={onClose}>음성·작업으로</button>
      </div>

      <div className="core-toolbar">
        <audio
          ref={audioRef}
          src={audioUrl || undefined}
          controls
          preload="metadata"
          onTimeUpdate={(event) => {
            if (stopAt.current !== null && event.currentTarget.currentTime >= stopAt.current) {
              event.currentTarget.pause();
              stopAt.current = null;
            }
          }}
        />
        <div className="export-actions">
          {(["txt", "csv", "json"] as const).map((format) => (
            <button key={format} className="button secondary" onClick={() => void api.downloadRun(context, format)}>
              {format.toUpperCase()} 다운로드
            </button>
          ))}
        </div>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {message && <p className="success" role="status">{message}</p>}

      <div className="core-editor-grid">
        <ol className="utterance-list" aria-label="통합 전사 발화">
          {transcript.segments.map((segment) => (
            <li key={segment.id}>
              <button
                className={`utterance-row ${segment.id === selectedId ? "selected" : ""}`}
                onClick={() => void playSegment(segment)}
              >
                <span className={`agreement-badge ${segment.agreement.toLowerCase()}`}>
                  {agreementLabel[segment.agreement]}
                </span>
                <span className="utterance-speaker">{segment.speaker}</span>
                <span className="utterance-time">{clock(segment.start_ms)}–{clock(segment.end_ms)}</span>
                <span className="utterance-text">{segment.text || "(빈 발화)"}</span>
              </button>
            </li>
          ))}
        </ol>

        {selected && draft && (
          <aside className="utterance-editor" aria-label="선택 발화 편집">
            <div className="speaker-edit">
              {speakerEdit ? (
                <>
                  <input
                    aria-label="화자 이름"
                    value={speakerName}
                    maxLength={30}
                    autoFocus
                    onChange={(event) => setSpeakerName(event.target.value)}
                  />
                  <button className="button primary" disabled={busy} onClick={() => void renameSpeaker()}>전체 변경</button>
                  <button className="button secondary" onClick={() => setSpeakerEdit(false)}>취소</button>
                </>
              ) : (
                <button className="speaker-name" onDoubleClick={() => setSpeakerEdit(true)}>
                  {selected.speaker} <small>더블클릭해 전체 이름 변경</small>
                </button>
              )}
            </div>

            <h2>모델별 결과</h2>
            <div className="candidate-list">
              {selected.candidates.map((candidate) => (
                <button
                  key={candidate.provider}
                  className={`candidate ${draft.text === candidate.text ? "selected" : ""}`}
                  onClick={() => setDraft({ ...draft, text: candidate.text })}
                >
                  <strong>{candidate.provider}</strong>
                  <span>{candidate.text || "결과 없음"}</span>
                </button>
              ))}
            </div>

            <label className="field">
              최종 발화문
              <textarea
                rows={7}
                value={draft.text}
                disabled={busy}
                onChange={(event) => setDraft({ ...draft, text: event.target.value })}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
                  const target = event.currentTarget;
                  if (target.selectionStart !== target.selectionEnd) return;
                  event.preventDefault();
                  void splitAt(target.selectionStart);
                }}
              />
            </label>
            <p className="muted">문장 사이에 커서를 두고 Enter를 누르면 두 발화로 나뉩니다. 줄바꿈은 Shift+Enter입니다.</p>
            <label className="review-check">
              <input
                type="checkbox"
                checked={draft.status === "REVIEWED"}
                onChange={(event) => setDraft({ ...draft, status: event.target.checked ? "REVIEWED" : "NEEDS_REVIEW" })}
              />
              이 발화 검토 완료
            </label>
            <button className="button primary" disabled={busy} onClick={() => void save()}>
              {busy ? "저장 중…" : "발화 저장"}
            </button>
          </aside>
        )}
      </div>
    </section>
  );
}
