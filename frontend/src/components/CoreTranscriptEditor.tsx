import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import { segmentRange, validateAudioInfo } from "../services/original-audio";
import type { ClovaAlignment, QualityReport, ReviewContext, Segment, SegmentDraft, Transcript } from "../types";

const agreementLabel: Record<Segment["agreement"], string> = {
  AGREED: "모든 결과 일치",
  PARTIAL_AGREEMENT: "일부 결과 일치",
  DISAGREEMENT: "모두 다름",
  SINGLE_PROVIDER: "단일 결과",
  HUMAN_ADDED: "직접 작성",
};

function clock(milliseconds: number | null) {
  if (milliseconds === null) return "시각 없음";
  const seconds = Math.floor(milliseconds / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function agreementText(segment: Segment) {
  const evidence = segment.agreement_evidence;
  if (!evidence) return agreementLabel[segment.agreement];
  if (segment.agreement === "AGREED") return `${evidence.represented_providers}개 결과 모두 일치`;
  if (segment.agreement === "PARTIAL_AGREEMENT") return `${evidence.exact_text_support}/${evidence.represented_providers}개 결과 일치`;
  return agreementLabel[segment.agreement];
}

const reasonLabel: Record<string, string> = {
  NEGATION_DIFFERENCE: "부정 표현 차이",
  NUMBER_DIFFERENCE: "수치 차이",
  UNIT_DIFFERENCE: "단위 차이",
  TERM_DIFFERENCE: "과학 용어 차이",
  DIRECTION_DIFFERENCE: "증가·감소 등 방향 표현 차이",
  START_ONLY_TIMESTAMPS: "클로바노트는 시작 시각만 제공",
  COARSE_TIMESTAMPS: "조각 단위 시각",
  SPEAKER_UNCERTAIN: "화자 판정 불확실",
  TIMING_MISSING: "시작·종료 시각 없음",
  TIME_ALIGNMENT_UNCERTAIN: "시간 정렬 불확실",
  LONG_SEGMENT: "20초 이상 긴 발화 후보",
  FIXED_CHUNK_DURATION: "고정 30초 조각 의심",
  TEXT_DISAGREEMENT: "전사문 불일치",
  PROVIDER_MISSING: "제공자 결과 누락 의심",
  OVERLAPPING_SEGMENTS: "같은 제공자의 구간 겹침",
};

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
  const positionKey = `sciencetalk-review-position-${context.project_id}-${context.job_id}-${context.run_id}`;
  const [selectedId, setSelectedId] = useState(() => {
    try {
      const saved = window.sessionStorage.getItem(positionKey);
      return saved && transcript.segments.some((segment) => segment.id === saved)
        ? saved
        : transcript.segments[0]?.id || "";
    } catch {
      return transcript.segments[0]?.id || "";
    }
  });
  const selected = transcript.segments.find((segment) => segment.id === selectedId) || null;
  const [draft, setDraft] = useState<SegmentDraft | null>(null);
  const [speakerEdit, setSpeakerEdit] = useState(false);
  const [speakerName, setSpeakerName] = useState("");
  const [speakerUndo, setSpeakerUndo] = useState<{
    speakerId?: string;
    from: string;
    to: string;
  } | null>(null);
  const [identityTarget, setIdentityTarget] = useState("");
  const [identityMode, setIdentityMode] = useState<"MERGE" | "SPLIT">("MERGE");
  const [identityPreview, setIdentityPreview] = useState<{ affected_segment_ids: string[]; affected_count: number; can_apply: boolean } | null>(null);
  const [identityEventId, setIdentityEventId] = useState<string | null>(null);
  const [identitySegmentIds, setIdentitySegmentIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving" | "error">("saved");
  const [quality, setQuality] = useState<QualityReport | null>(null);
  const [clovaAlignment, setClovaAlignment] = useState<ClovaAlignment | null>(null);
  const [clovaSearch, setClovaSearch] = useState("");
  const [priorityFilter, setPriorityFilter] = useState<"all" | "high" | "normal" | "low">("all");
  const [speakerFilter, setSpeakerFilter] = useState("all");
  const [unconfirmedOnly, setUnconfirmedOnly] = useState(false);
  const draftDirty = useRef(false);
  const autosaveRunning = useRef(false);
  const [audioUrl, setAudioUrl] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const audioLoad = useRef<Promise<string> | null>(null);
  const audioLoadController = useRef<AbortController | null>(null);
  const stopAt = useRef<number | null>(null);

  useEffect(() => {
    if (!transcript.segments.some((segment) => segment.id === selectedId)) {
      setSelectedId(transcript.segments[0]?.id || "");
      return;
    }
    try { window.sessionStorage.setItem(positionKey, selectedId); } catch { /* session storage is optional */ }
  }, [positionKey, selectedId, transcript.segments]);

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
    draftDirty.current = false;
    setSaveState("saved");
  }, [selected?.id, selected?.revision]);

  useEffect(() => {
    if (typeof api.clovaMatches !== "function") return;
    const controller = new AbortController();
    void api.clovaMatches(context, controller.signal).then(setClovaAlignment).catch(() => undefined);
    return () => controller.abort();
  }, [context.project_id, context.job_id, context.run_id]);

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

  function updateDraft(next: SegmentDraft) {
    draftDirty.current = true;
    setSaveState("dirty");
    setDraft(next);
  }

  async function saveDraft(nextDraft = draft) {
    if (!selected || !nextDraft) throw new Error("저장할 발화를 선택하세요.");
    const saved = await api.saveRunSegment(context, selected.id, nextDraft, crypto.randomUUID());
    replaceSegment(saved);
    draftDirty.current = false;
    setSaveState("saved");
    setDraft({
      revision: saved.revision,
      text: saved.text,
      speaker: saved.speaker,
      status: saved.status,
    });
    return saved;
  }

  useEffect(() => {
    if (!draft || !draftDirty.current || autosaveRunning.current) return;
    const timer = window.setTimeout(() => {
      if (!draftDirty.current || autosaveRunning.current) return;
      autosaveRunning.current = true;
      setSaveState("saving");
      void saveDraft(draft)
        .then(() => setMessage("자동 저장했습니다."))
        .catch((cause) => {
          setSaveState("error");
          setError(cause instanceof Error ? cause.message : "자동 저장에 실패했습니다. 저장 버튼으로 다시 시도하세요.");
        })
        .finally(() => { autosaveRunning.current = false; });
    }, 900);
    return () => window.clearTimeout(timer);
  }, [draft?.text, draft?.speaker, draft?.status, draft?.revision, selected?.id]);

  async function save() {
    if (!draft) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await saveDraft(draft);
      setMessage("저장했습니다.");
      setSaveState("saved");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "저장하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  async function loadQuality() {
    if (typeof api.reviewQuality !== "function") return;
    setBusy(true); setError("");
    try { setQuality(await api.reviewQuality(context)); setMessage("최종 품질 검사를 완료했습니다."); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "품질 검사를 불러오지 못했습니다."); }
    finally { setBusy(false); }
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
        .filter((segment) => selected.speaker_id
          ? segment.speaker_id === selected.speaker_id
          : segment.speaker === selected.speaker)
        .map((segment) => [segment.id, segment.revision]),
    );
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const from = selected.speaker;
      const to = speakerName.trim();
      const next = await api.renameRunSpeaker(context, {
        request_id: crypto.randomUUID(),
        speaker_id: selected.speaker_id || undefined,
        from_speaker: from,
        to_speaker: to,
        segment_revisions: revisions,
      });
      setTranscript(next);
      setSpeakerUndo({ speakerId: selected.speaker_id || undefined, from, to });
      setSpeakerEdit(false);
      setMessage(`같은 화자의 발화 ${Object.keys(revisions).length}개 이름을 바꿨습니다.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "화자 이름을 바꾸지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  async function undoSpeakerRename() {
    if (!speakerUndo || busy) return;
    const revisions = Object.fromEntries(
      transcript.segments
        .filter((segment) => speakerUndo.speakerId
          ? segment.speaker_id === speakerUndo.speakerId
          : segment.speaker === speakerUndo.to)
        .map((segment) => [segment.id, segment.revision]),
    );
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const next = await api.renameRunSpeaker(context, {
        request_id: crypto.randomUUID(),
        speaker_id: speakerUndo.speakerId,
        from_speaker: speakerUndo.to,
        to_speaker: speakerUndo.from,
        segment_revisions: revisions,
      });
      setTranscript(next);
      setSpeakerUndo(null);
      setMessage("발화자 이름 변경을 되돌렸습니다.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "화자 이름 변경을 되돌리지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  async function previewIdentity() {
    if (!selected?.speaker_id || !identityTarget.trim() || busy) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const next = await api.speakerIdentityPreview(context, {
        operation: identityMode, source_speaker_id: selected.speaker_id,
        target_speaker_id: identityTarget.trim(), segment_ids: identityMode === "SPLIT" ? [selected.id] : undefined,
      });
      setIdentityPreview(next); setIdentitySegmentIds(next.affected_segment_ids);
      setMessage(`${next.affected_count}개 발화에 적용할 수 있습니다. 확인 후 적용하세요.`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "화자 ID 미리보기에 실패했습니다."); }
    finally { setBusy(false); }
  }

  async function applyIdentity() {
    if (!selected?.speaker_id || !identityTarget.trim() || !identityPreview?.can_apply || busy) return;
    const revisions = Object.fromEntries(identityPreview.affected_segment_ids.map((id) => [id, transcript.segments.find((s) => s.id === id)?.revision]).filter(([, revision]) => typeof revision === "number"));
    setBusy(true); setError(""); setMessage("");
    try {
      const next = await api.changeSpeakerIdentity(context, {
        request_id: crypto.randomUUID(), operation: identityMode,
        source_speaker_id: selected.speaker_id, target_speaker_id: identityTarget.trim(),
        segment_ids: identityMode === "SPLIT" ? [selected.id] : undefined, segment_revisions: revisions as Record<string, number>,
      });
      setTranscript(next); setIdentityEventId(next.speaker_identity_event_id || null); setIdentityPreview(null); setMessage("화자 ID 관계를 저장했습니다. 원본 전사 결과는 변경하지 않았습니다.");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "화자 ID 변경에 실패했습니다."); }
    finally { setBusy(false); }
  }

  async function replayIdentity(direction: "undo" | "redo") {
    if (!identityEventId || busy) return;
    const revisions = Object.fromEntries(transcript.segments.filter((segment) => identitySegmentIds.includes(segment.id)).map((segment) => [segment.id, segment.revision]));
    setBusy(true); setError(""); setMessage("");
    try {
      const next = await api.replaySpeakerIdentity(context, direction, { request_id: crypto.randomUUID(), target_event_id: identityEventId, segment_revisions: revisions });
      setTranscript(next); setMessage(direction === "undo" ? "화자 ID 변경을 되돌렸습니다." : "화자 ID 변경을 다시 적용했습니다.");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "화자 ID 변경을 되돌리지 못했습니다."); }
    finally { setBusy(false); }
  }

  const selectedAxis = selected && clovaAlignment?.common_time_axis.find((axis) =>
    selected.start_ms !== null && selected.end_ms !== null && axis.start_ms < selected.end_ms! && axis.end_ms > selected.start_ms!
  );
  const selectedClovaSentenceIds = new Set(
    (clovaAlignment?.matches || []).filter((match) => selectedAxis && match.axis_ids.includes(selectedAxis.id)).map((match) => match.sentence_id),
  );

  function toggleClovaSentence(sentenceId: string) {
    if (!clovaAlignment || !selectedAxis) return;
    const links = { ...(clovaAlignment.manual?.links || {}) };
    const current = new Set(links[sentenceId] || []);
    if (current.has(selectedAxis.id)) current.delete(selectedAxis.id); else current.add(selectedAxis.id);
    if (current.size) links[sentenceId] = [...current]; else delete links[sentenceId];
    setClovaAlignment({ ...clovaAlignment, manual: { revision: clovaAlignment.manual?.revision || 0, links, unlinked_sentence_ids: clovaAlignment.manual?.unlinked_sentence_ids || [] } });
  }

  async function saveClovaMatching() {
    if (!clovaAlignment || !selectedAxis || typeof api.saveClovaMatches !== "function") return;
    setBusy(true); setError("");
    try {
      const next = await api.saveClovaMatches(context, {
        request_id: crypto.randomUUID(), expected_revision: clovaAlignment.manual?.revision || 0,
        links: clovaAlignment.manual?.links || {}, unlinked_sentence_ids: clovaAlignment.manual?.unlinked_sentence_ids || [],
      });
      setClovaAlignment(next); setMessage("수동 CLOVA 매칭을 저장했습니다. 원본 XLSX와 자동 정렬 결과는 보존됩니다.");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "수동 CLOVA 매칭 저장에 실패했습니다."); }
    finally { setBusy(false); }
  }

  return (
    <section className="core-editor">
      <div className="core-editor-header">
        <div>
          <h1>{transcript.title}</h1>
          <p>발화를 눌러 듣고, 확보된 모델 결과 중 하나를 선택하거나 직접 수정하세요.</p>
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
          <button className="button secondary" disabled={busy} onClick={() => void loadQuality()}>최종 품질 검사</button>
        </div>
      </div>

      <div className="review-filters" aria-label="검토 필터">
        <label>우선순위<select value={priorityFilter} onChange={(event) => setPriorityFilter(event.target.value as typeof priorityFilter)}><option value="all">전체</option><option value="high">높음</option><option value="normal">보통</option><option value="low">낮음</option></select></label>
        <label>화자<select value={speakerFilter} onChange={(event) => setSpeakerFilter(event.target.value)}><option value="all">전체 화자</option>{Array.from(new Set(transcript.segments.map((segment) => segment.speaker))).map((speaker) => <option key={speaker} value={speaker}>{speaker}</option>)}</select></label>
        <label><input type="checkbox" checked={unconfirmedOnly} onChange={(event) => setUnconfirmedOnly(event.target.checked)} /> 미확인만</label>
        <span className="muted">{saveState === "saving" ? "자동 저장 중…" : saveState === "dirty" ? "저장되지 않은 수정" : saveState === "error" ? "자동 저장 실패 · 저장 버튼으로 재시도" : "저장됨"}</span>
      </div>

      {quality && <div className={`quality-summary ${quality.finalized ? "quality-ok" : "quality-warning"}`} role="status">
        <strong>{quality.finalized ? "품질 검사: 해결할 경고 없음" : "품질 검사: 검토가 필요한 항목이 있습니다."}</strong>
        <span>무결성 오류 {quality.counts.integrity_errors}개 · 확인 권장 {quality.counts.review_recommended}개 · 정보 {quality.counts.informational}개</span>
        {!quality.finalized && <small>경고를 확인한 뒤에도 검토 중 상태로 내보낼 수 있습니다.</small>}
      </div>}

      {error && <p className="error" role="alert">{error}</p>}
      {message && <p className="success" role="status">{message}</p>}

      <div className="core-editor-grid">
        <ol className="utterance-list" aria-label="통합 전사 발화">
          {transcript.segments.filter((segment) =>
            (priorityFilter === "all" || segment.priority === priorityFilter) &&
            (speakerFilter === "all" || segment.speaker === speakerFilter) &&
            (!unconfirmedOnly || segment.status !== "REVIEWED")
          ).map((segment) => (
            <li key={segment.id}>
              <button
                className={`utterance-row ${segment.id === selectedId ? "selected" : ""}`}
                onClick={() => void playSegment(segment)}
              >
                <span className={`agreement-badge ${segment.agreement.toLowerCase()}`}>
                  {agreementText(segment)}
                </span>
                {segment.alignment_confidence && segment.alignment_confidence !== "HIGH" && (
                  <span className="muted">정렬 {segment.alignment_confidence === "MEDIUM" ? "확인 권장" : "불확실"}</span>
                )}
                {segment.priority && (
                  <span className={`priority-badge ${segment.priority}`}>
                    검토 {segment.priority === "high" ? "높음" : segment.priority === "normal" ? "보통" : "낮음"} ({segment.priority_score ?? 0})
                  </span>
                )}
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
            {speakerUndo && (
              <button className="button secondary" disabled={busy} onClick={() => void undoSpeakerRename()}>
                이름 변경 되돌리기
              </button>
            )}
            {selected.speaker_id && (
              <details className="speaker-identity-tools">
                <summary>화자 ID 병합·분리</summary>
                <p className="muted">연구자 승인 후 저장됩니다. 표시 이름 변경과 별개이며 원본 제공자 결과는 보존합니다.</p>
                <label className="field">작업<select value={identityMode} onChange={(event) => { setIdentityMode(event.target.value as "MERGE" | "SPLIT"); setIdentityPreview(null); }}><option value="MERGE">대표 ID로 병합</option><option value="SPLIT">선택 발화를 새 ID로 분리</option></select></label>
                <label className="field">새 대표/분리 화자 ID<input value={identityTarget} maxLength={100} onChange={(event) => { setIdentityTarget(event.target.value); setIdentityPreview(null); }} /></label>
                <button className="button secondary" disabled={busy || !identityTarget.trim()} onClick={() => void previewIdentity()}>영향 범위 미리보기</button>
                {identityPreview && <p className="muted">영향 발화 {identityPreview.affected_count}개 · {identityPreview.can_apply ? "적용 가능" : "적용 불가"}</p>}
                <button className="button primary" disabled={busy || !identityPreview?.can_apply} onClick={() => void applyIdentity()}>승인하고 ID 적용</button>
                {identityEventId && <div><button className="button secondary" disabled={busy} onClick={() => void replayIdentity("undo")}>ID 변경 되돌리기</button><button className="button secondary" disabled={busy} onClick={() => void replayIdentity("redo")}>ID 변경 다시 실행</button></div>}
              </details>
            )}

            <h2>모델별 결과</h2>
            <p className="muted">
              다수결은 정답으로 확정하지 않습니다.
              {selected.agreement_evidence && ` 정확히 같은 결과 ${selected.agreement_evidence.exact_text_support}/${selected.agreement_evidence.represented_providers}개.`}
            </p>
            {selected.reasons.length > 0 && (
              <p className="comparison-flags">검토 근거: {selected.reasons.map((reason) => reasonLabel[reason] || reason).join(" · ")}</p>
            )}
            {selected.priority_reason_labels && selected.priority_reason_labels.length > 0 && (
              <p className="muted">우선순위 근거: {selected.priority_reason_labels.join(" · ")}</p>
            )}
            {selected.review_dimensions && (
              <p className="muted">
                검토 상태 · 전사 {selected.review_dimensions.transcript} · 화자 {selected.review_dimensions.speaker} · 경계 {selected.review_dimensions.boundary} · 연구자 {selected.review_dimensions.researcher}
              </p>
            )}
            {clovaAlignment?.status === "AVAILABLE" && selectedAxis && (
              <details className="clova-manual-matching">
                <summary>CLOVA 문장 수동 연결 · {selectedAxis.id}</summary>
                <p className="muted">자동 후보를 바꾸려면 문장을 선택하세요. 연결은 연구자 승인 후 별도 이력으로 저장됩니다.</p>
                <input aria-label="CLOVA 문장 검색" placeholder="CLOVA 문장 검색" value={clovaSearch} onChange={(event) => setClovaSearch(event.target.value)} />
                <div className="candidate-list">
                  {clovaAlignment.sentences.filter((sentence) => sentence.text.toLowerCase().includes(clovaSearch.trim().toLowerCase()) || sentence.source_start_ms === null || (selected.start_ms !== null && sentence.source_start_ms !== null && sentence.source_start_ms >= selected.start_ms - 3000 && sentence.source_start_ms <= (selected.end_ms || selected.start_ms) + 3000)).map((sentence) => (
                    <button key={sentence.id} className={`candidate ${selectedClovaSentenceIds.has(sentence.id) ? "selected" : ""}`} onClick={() => toggleClovaSentence(sentence.id)}>
                      <strong>{sentence.speaker_label || "CLOVA"} · {sentence.id}</strong><span>{sentence.text}</span>
                    </button>
                  ))}
                </div>
                <button className="button primary" disabled={busy} onClick={() => void saveClovaMatching()}>수동 연결 승인·저장</button>
                {clovaAlignment.unlinked_sentence_ids && <p className="muted">미정렬 문장 {clovaAlignment.unlinked_sentence_ids.length}개</p>}
              </details>
            )}
            <div className="candidate-list">
              {selected.candidates.map((candidate) => (
                <button
                  key={candidate.provider}
                  className={`candidate ${draft.text === candidate.text ? "selected" : ""}`}
                  onClick={() => updateDraft({ ...draft, text: candidate.text })}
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
                onChange={(event) => updateDraft({ ...draft, text: event.target.value })}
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
                onChange={(event) => updateDraft({ ...draft, status: event.target.checked ? "REVIEWED" : "NEEDS_REVIEW" })}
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
