import DuplicateReviewPanel from "./DuplicateReviewPanel";
import ValidationPipelinePanel from "./ValidationPipelinePanel";
import { useEffect, useRef, useState } from "react";
import { Check, Download, FileText, Save, X } from "lucide-react";
import type {
  ReviewContext,
  ReviewEvent,
  Segment,
  SegmentDraft,
  Transcript,
  StructureAction,
} from "../types";
import { api, ApiError } from "../services/api";
import { draftChanged, validDraftTiming } from "../services/review-draft";
import OriginalAudio, { type AudioPlayback } from "./OriginalAudio";
import AudioMetadata from "./AudioMetadata";
import SegmentStructureControls from "./SegmentStructureControls";
import AudioCoveragePanel from "./AudioCoveragePanel";
import ManualDeletionControl from "./ManualDeletionControl";
import DeletedUtterancesPanel from "./DeletedUtterancesPanel";
import TermStatisticsPanel from "./TermStatisticsPanel";
import SnapshotPanel from "./SnapshotPanel";
import StudyTimingPanel from "./StudyTimingPanel";
import type { SnapshotInput } from "../types/snapshots";
import ReviewSummary from "./ReviewSummary";
import ScienceTermsPanel from "./ScienceTermsPanel";
import { manualAdditionKey } from "../services/manual-addition";
import StructureUndoControl, {
  StructureRedoControl,
} from "./StructureUndoControl";
import {
  followTranscriptRow,
  type PlaybackCursor,
} from "../services/transcript-timeline";

export function time(ms: number | null) {
  if (ms === null) return "시간 미상";
  return `${Math.floor(ms / 60000)
    .toString()
    .padStart(2, "0")}:${Math.floor((ms / 1000) % 60)
    .toString()
    .padStart(2, "0")}`;
}

function EditPanel({
  segment,
  onSaved,
  draftScope,
  context,
  writable,
  canDelete = false,
  onReload,
  onDirty,
  autoSave,
  durationMs,
  nextSegment,
  onStructure,
  position,
  structurePending = false,
}: {
  segment: Segment;
  onSaved: (segment: Segment) => void;
  draftScope: string;
  context?: ReviewContext;
  writable: boolean;
  canDelete?: boolean;
  onReload?: () => Promise<void>;
  onDirty: (dirty: boolean) => void;
  autoSave: boolean;
  durationMs?: number;
  nextSegment?: Segment;
  onStructure: (action: StructureAction) => Promise<void>;
  position: () => number | null;
  structurePending?: boolean;
}) {
  const draftKey = `sciencetalk-v2-${draftScope}-${segment.id}`;
  const textArea = useRef<HTMLTextAreaElement>(null);
  const [draft, setDraft] = useState<SegmentDraft>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(draftKey) || "null");
      if (
        writable &&
        Number.isInteger(saved?.revision) &&
        typeof saved.text === "string" &&
        typeof saved.speaker === "string" &&
        ["NEEDS_REVIEW", "REVIEWED", "UNRESOLVED"].includes(saved.status) &&
        (!saved.timing ||
          [saved.timing.start_ms, saved.timing.end_ms].every(
            (v) => v === null || Number.isSafeInteger(v),
          ))
      )
        return saved;
    } catch {
      /* 복구할 초안이 없으면 서버 값을 사용한다. */
    }
    return {
      text: segment.text,
      speaker: segment.speaker,
      status: segment.status,
      revision: segment.revision,
    };
  });
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef({ key: "", id: "" });
  const saving = useRef(false);
  const [blockedAutoSave, setBlockedAutoSave] = useState("");
  const outdated = draft.revision !== segment.revision;
  const changed = draftChanged(draft, segment);
  const timingValid = validDraftTiming(draft, durationMs);
  const timing = draft.timing || {
    start_ms: segment.start_ms,
    end_ms: segment.end_ms,
  };
  const draftFingerprint = JSON.stringify(draft);
  const saveLatest = useRef<() => Promise<void>>(async () => {});
  useEffect(() => {
    if (
      !autoSave ||
      !context ||
      !writable ||
      busy ||
      outdated ||
      !changed ||
      !timingValid ||
      !draft.speaker.trim() ||
      blockedAutoSave === draftFingerprint
    )
      return;
    const timer = window.setTimeout(() => void saveLatest.current(), 1200);
    return () => window.clearTimeout(timer);
  }, [
    autoSave,
    context,
    writable,
    busy,
    outdated,
    changed,
    timingValid,
    draftFingerprint,
    blockedAutoSave,
  ]);
  function change(next: Partial<SegmentDraft>) {
    const updated = { ...draft, ...next };
    setDraft(updated);
    onDirty(draftChanged(updated, segment));
    try {
      localStorage.setItem(draftKey, JSON.stringify(updated));
      setMessage("초안 보관 중 · 저장 필요");
    } catch {
      setMessage("초안 보관 실패 · 저장하세요.");
    }
  }
  async function save(status = draft.status) {
    if (!writable || busy || saving.current || outdated || !timingValid) return;
    saving.current = true;
    setBusy(true);
    setMessage("저장 중…");
    try {
      const payload = { ...draft, status };
      const fingerprint = JSON.stringify(payload);
      if (pending.current.key !== fingerprint)
        pending.current = { key: fingerprint, id: crypto.randomUUID() };
      const result = context
        ? await api.saveRunSegment(
            context,
            segment.id,
            payload,
            pending.current.id,
          )
        : await api.save(segment.id, payload);
      onSaved(result);
      onDirty(false);
      setDraft({
        text: result.text,
        speaker: result.speaker,
        status: result.status,
        revision: result.revision,
      });
      pending.current = { key: "", id: "" };
      try {
        // A response from a closed editor must not erase a newer recovered draft.
        if (localStorage.getItem(draftKey) === draftFingerprint)
          localStorage.removeItem(draftKey);
      } catch {
        /* 서버 저장은 완료됨 */
      }
      setMessage("저장됨");
    } catch (error) {
      setBlockedAutoSave(draftFingerprint);
      setMessage(
        error instanceof Error ? error.message : "저장 실패 · 초안 유지",
      );
      if (error instanceof ApiError && error.status === 409 && onReload) {
        try {
          await onReload();
        } catch {
          /* 초안과 오류 안내 유지 */
        }
      }
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  saveLatest.current = () => save();
  return (
    <aside className="edit-panel" aria-label="발화 검토">
      <div className="panel-heading">
        <span className="tiny-pill">
          {time(segment.start_ms)}–{time(segment.end_ms)}
        </span>
      </div>
      <h3>
        {segment.manually_added
          ? segment.candidates.length
            ? "제공자 원문 · 직접 추가 포함"
            : "연구자 직접 추가"
          : context
            ? "제공자 원문"
            : "전사 후보"}
      </h3>
      {segment.manually_added && !segment.candidates.length && (
        <p className="muted">제공자 원문이 없는 직접 추가 발화입니다.</p>
      )}
      <div className="candidates">
        {segment.candidates.map((c, i) => (
          <div className="candidate" key={c.provider}>
            <span>
              <i className={`provider-dot provider-${i}`} />
              {c.provider}
            </span>
            <p>{c.text}</p>
          </div>
        ))}
      </div>
      {outdated && writable && (
        <div className="error" role="alert">
          <p>저장본이 바뀌었습니다. 초안을 유지했습니다.</p>
          <p>
            최신 저장본: {segment.speaker} · {segment.text}
          </p>
          <button
            className="button secondary"
            onClick={() => change({ revision: segment.revision })}
          >
            최신 저장본 확인 · 내 초안으로 검토
          </button>
        </div>
      )}
      <label className="field">
        화자
        <input
          maxLength={30}
          value={writable ? draft.speaker : segment.speaker}
          disabled={!writable || busy}
          onChange={(e) => change({ speaker: e.target.value })}
        />
      </label>
      <label className="field">
        전사문
        <textarea
          ref={textArea}
          rows={4}
          maxLength={5000}
          value={writable ? draft.text : segment.text}
          disabled={!writable || busy}
          onChange={(e) => change({ text: e.target.value })}
        />
      </label>
      <label className="field">
        검토 상태
        <select
          value={writable ? draft.status : segment.status}
          disabled={!writable || busy}
          onChange={(e) =>
            change({ status: e.target.value as SegmentDraft["status"] })
          }
        >
          <option value="NEEDS_REVIEW">검토 전</option>
          <option value="REVIEWED">확인 완료</option>
          <option value="UNRESOLVED">확인 불가능</option>
        </select>
      </label>
      {context && (
        <fieldset className="timing-edit" disabled={!writable || busy}>
          <legend>발화 시각</legend>
          <div className="comparison-controls">
            <label className="field">
              시작(초)
              <input
                type="number"
                step="0.001"
                min="0"
                max={durationMs === undefined ? undefined : durationMs / 1000}
                value={timing.start_ms === null ? "" : timing.start_ms / 1000}
                onChange={(event) =>
                  change({
                    timing: {
                      ...timing,
                      start_ms:
                        event.target.value === ""
                          ? null
                          : Math.round(Number(event.target.value) * 1000),
                    },
                  })
                }
              />
            </label>
            <label className="field">
              종료(초)
              <input
                type="number"
                step="0.001"
                min="0"
                max={durationMs === undefined ? undefined : durationMs / 1000}
                value={timing.end_ms === null ? "" : timing.end_ms / 1000}
                onChange={(event) =>
                  change({
                    timing: {
                      ...timing,
                      end_ms:
                        event.target.value === ""
                          ? null
                          : Math.round(Number(event.target.value) * 1000),
                    },
                  })
                }
              />
            </label>
          </div>
          {!timingValid && (
            <p role="alert" className="error">
              0 ≤ 시작 &lt; 종료 ≤ 음성 길이로 입력하세요. 시간 미상은 두 칸을
              비우세요.
            </p>
          )}
          <button
            className="button text-button"
            type="button"
            onClick={() =>
              change({
                timing: {
                  start_ms:
                    segment.original_start_ms !== undefined
                      ? segment.original_start_ms
                      : segment.start_ms,
                  end_ms:
                    segment.original_end_ms !== undefined
                      ? segment.original_end_ms
                      : segment.end_ms,
                },
              })
            }
          >
            원본 시각 사용
          </button>
          <span className="muted">
            {segment.timestamp_source === "researcher"
              ? "연구자 수정 시각"
              : segment.timestamp_source === "chunk"
                ? "조각 단위 시각"
                : "원본 시각 보존"}
          </span>
        </fieldset>
      )}
      {writable && (
        <div className="edit-actions">
          <button
            className="button secondary"
            disabled={busy || outdated || !draft.speaker.trim() || !timingValid}
            onClick={() => void save()}
          >
            <Save size={16} />
            저장
          </button>
          <button
            className="button primary"
            disabled={busy || outdated || !draft.speaker.trim() || !timingValid}
            onClick={() => void save("REVIEWED")}
          >
            <Check size={17} />
            확인 완료
          </button>
        </div>
      )}
      <p className="save-message" role="status">
        {structurePending
          ? "발화 저장 중…"
          : !writable
            ? "읽기 전용"
            : message || `저장본 · v${segment.revision}`}
      </p>
      {context &&
        canDelete &&
        segment.manually_added &&
        segment.agreement === "HUMAN_ADDED" &&
        segment.source_segment_ids?.length === 0 &&
        segment.candidates.length === 0 && (
          <ManualDeletionControl
            key={`delete:${segment.id}`}
            segment={segment}
            disabled={!writable || busy || changed || outdated || !timingValid}
            onDelete={() => onStructure({ kind: "delete" })}
          />
        )}
      {context && (
        <SegmentStructureControls
          key={segment.id}
          segment={segment}
          next={nextSegment}
          disabled={!writable || busy || changed || outdated || !timingValid}
          position={position}
          cursorOffset={() => {
            const prefix = segment.text.slice(
              0,
              textArea.current?.selectionStart ?? 0,
            );
            const offset = Array.from(prefix).length;
            return Array.from(segment.text).slice(0, offset).join("") === prefix
              ? offset
              : null;
          }}
          onExecute={onStructure}
        />
      )}
    </aside>
  );
}

function RunHistory({
  context,
  version,
}: {
  context: ReviewContext;
  version: number | string;
}) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<ReviewEvent[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!open) return;
    let alive = true;
    setLoading(true);
    setError("");
    void api
      .runHistory(context)
      .then((data) => {
        if (alive) {
          setItems(data.items);
          setNext(data.next_offset);
        }
      })
      .catch((e) => {
        if (alive) setError(e.message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open, context.project_id, context.job_id, context.run_id, version]);
  return (
    <details
      className="review-history settings-card"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>수정 이력</summary>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!loading && !items.length && <p>저장된 수정 이력이 없습니다.</p>}
      {items.map((event) => (
        <article key={event.id}>
          <strong>
            {event.editor_name} ·{" "}
            {new Date(event.created_at).toLocaleString("ko-KR")}
          </strong>
          {event.operation ? (
            <>
              <p>
                {event.operation === "DEDUPLICATE" ||
                event.operation === "RESTORE_DUPLICATE" ||
                event.undo_of_operation === "DEDUPLICATE" ||
                event.redo_of_operation === "DEDUPLICATE" ||
                event.undo_of_operation === "RESTORE_DUPLICATE" ||
                event.redo_of_operation === "RESTORE_DUPLICATE"
                  ? `${event.operation === "RESTORE_DUPLICATE" || event.undo_of_operation === "RESTORE_DUPLICATE" || event.redo_of_operation === "RESTORE_DUPLICATE" ? "중복 처리 복원" : "경계 중복 제외"}${event.operation === "UNDO" ? " 되돌리기" : event.operation === "REDO" ? " 다시 실행" : ""}`
                  : event.operation === "RESTORE"
                    ? "삭제 발화 선택 복원"
                    : event.operation === "UNDO" &&
                        event.undo_of_operation === "RESTORE"
                      ? "발화 복원 되돌리기"
                      : event.operation === "REDO" &&
                          event.redo_of_operation === "RESTORE"
                        ? "발화 복원 다시 실행"
                        : event.operation === "DELETE"
                          ? "직접 추가 발화 삭제"
                          : event.operation === "UNDO" &&
                              event.undo_of_operation === "DELETE"
                            ? "발화 삭제 되돌리기"
                            : event.operation === "REDO" &&
                                event.redo_of_operation === "DELETE"
                              ? "발화 삭제 다시 실행"
                              : event.operation === "INSERT"
                                ? "발화 직접 추가"
                                : event.operation === "REDO" &&
                                    event.redo_of_operation === "INSERT"
                                  ? "발화 추가 다시 실행"
                                  : event.operation === "UNDO" &&
                                      event.undo_of_operation === "INSERT"
                                    ? "발화 추가 되돌리기"
                                    : event.operation === "REDO"
                                      ? event.redo_of_operation === "SPLIT"
                                        ? "분할 다시 실행"
                                        : "병합 다시 실행"
                                      : event.operation === "UNDO"
                                        ? event.undo_of_operation === "SPLIT"
                                          ? "분할 되돌리기"
                                          : "병합 되돌리기"
                                        : event.operation === "SPLIT"
                                          ? "발화 분할"
                                          : "발화 병합"}{" "}
                · 구성 v{event.after_structure_revision}
              </p>
              <p>
                이전:{" "}
                {event.before_segments
                  ?.map((s) => `${s.speaker} · ${s.text}`)
                  .join(" | ") || "없음"}
              </p>
              <p>
                이후:{" "}
                {event.after_segments
                  ?.map((s) => `${s.speaker} · ${s.text}`)
                  .join(" | ") || "없음"}
              </p>
            </>
          ) : (
            <>
              <p>
                {event.segment_id} · v{event.before?.revision} → v
                {event.after?.revision}
              </p>
              <p>
                이전: {event.before?.speaker} · {event.before?.text} ·{" "}
                {event.before?.status}
              </p>
              <p>
                이후: {event.after?.speaker} · {event.after?.text} ·{" "}
                {event.after?.status}
              </p>
            </>
          )}
        </article>
      ))}
      {loading && <p role="status">이력 불러오는 중…</p>}
      {next !== null && (
        <button
          className="button secondary"
          disabled={loading}
          onClick={() => {
            setLoading(true);
            void api
              .runHistory(context, next)
              .then((data) => {
                setItems((old) => [...old, ...data.items]);
                setNext(data.next_offset);
              })
              .catch((e) => setError(e.message))
              .finally(() => setLoading(false));
          }}
        >
          이력 더 보기
        </button>
      )}
    </details>
  );
}

export default function TranscriptEditor({
  transcript,
  setTranscript,
  onClose,
  draftScope,
  context,
  onReload,
}: {
  transcript: Transcript;
  setTranscript: (t: Transcript) => void;
  onClose: () => void;
  draftScope: string;
  context?: ReviewContext;
  onReload?: () => Promise<void>;
}) {
  const [selected, setSelected] = useState(transcript.segments[0]?.id || "");
  const [analysisTarget, setAnalysisTarget] = useState<{ id: string } | null>(
    null,
  );
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const segment = transcript.segments.find((s) => s.id === selected);
  const writable = transcript.writable !== false;
  const [dirtyIds, setDirtyIds] = useState<Set<string>>(() => new Set());
  const [autoSave, setAutoSave] = useState(true);
  const [structureBusy, setStructureBusy] = useState(false);
  const structureLock = useRef(false);
  const pendingStructure = useRef({ key: "", id: "" });
  const latest = useRef(transcript);
  async function preserveSnapshot(input: SnapshotInput) {
    if (!context || !writable || structureLock.current)
      throw new Error("저장 중입니다. 완료 후 보존하세요.");
    for (const s of latest.current.segments) {
      let draft;
      try {
        draft = JSON.parse(
          localStorage.getItem(`sciencetalk-v2-${draftScope}-${s.id}`) ||
            "null",
        );
      } catch {
        throw new Error("초안 상태를 확인할 수 없습니다. 초안을 확인하세요.");
      }
      if (dirtyIds.has(s.id) || (draft && draftChanged(draft, s)))
        throw new Error("저장하지 않은 초안이 있습니다. 저장 후 보존하세요.");
    }
    structureLock.current = true;
    setStructureBusy(true);
    try {
      return await api.createSnapshot(context, input);
    } finally {
      structureLock.current = false;
      setStructureBusy(false);
    }
  }
  const audioPlayback = useRef<AudioPlayback>(null);
  const [playback, setPlayback] = useState<PlaybackCursor>({
    segmentId: null,
    playing: false,
  });
  const [followPlayback, setFollowPlayback] = useState(true);
  const segmentList = useRef<HTMLDivElement>(null);
  const segmentRows = useRef(new Map<string, HTMLButtonElement>());
  useEffect(() => {
    if (analysisTarget)
      segmentRows.current
        .get(analysisTarget.id)
        ?.scrollIntoView?.({ block: "nearest" });
  }, [analysisTarget]);
  latest.current = transcript;
  useEffect(() => {
    setDirtyIds((previous) => {
      const active = new Set(transcript.segments.map((s) => s.id));
      const kept = [...previous].filter((id) => active.has(id));
      return kept.length === previous.size ? previous : new Set(kept);
    });
    if (selected && !transcript.segments.some((s) => s.id === selected)) {
      audioPlayback.current?.stop();
      setSelected(transcript.segments[0]?.id || "");
      setError("발화 구성이 바뀌었습니다. 이전 초안은 보관했습니다.");
    }
  }, [transcript.structure_revision, selected, transcript.segments]);
  const orphanDrafts: { id: string; draft: SegmentDraft }[] = [];
  try {
    const prefix = `sciencetalk-v2-${draftScope}-`;
    const activeDraftKeys = new Set(
      transcript.segments.map((s) => prefix + s.id),
    );
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key?.startsWith(prefix) || activeDraftKeys.has(key)) continue;
      try {
        const draft = JSON.parse(localStorage.getItem(key) || "null");
        if (typeof draft?.text === "string")
          orphanDrafts.push({ id: key.slice(prefix.length), draft });
      } catch {
        /* One corrupt draft must not hide other recoverable drafts. */
      }
    }
  } catch {
    /* Existing draft recovery remains available when storage can be read. */
  }
  const [downloadLink, setDownloadLink] = useState<{
    url: string;
    filename: string;
    format: string;
  } | null>(null);
  async function changeStructure(action: StructureAction) {
    if (
      !context ||
      ((action.kind === "split" ||
        action.kind === "merge" ||
        action.kind === "delete") &&
        !segment) ||
      !writable ||
      structureLock.current
    )
      return;
    for (const s of latest.current.segments) {
      let dirty = dirtyIds.has(s.id);
      try {
        const saved = JSON.parse(
          localStorage.getItem(`sciencetalk-v2-${draftScope}-${s.id}`) ||
            "null",
        );
        dirty ||= !!saved && draftChanged(saved, s);
      } catch {
        /* onDirty still protects current changes. */
      }
      if (dirty)
        throw new Error(
          action.kind === "undo" || action.kind === "redo"
            ? action.kind === "redo"
              ? "저장하지 않은 초안이 있습니다. 저장 후 다시 실행하세요."
              : "저장하지 않은 초안이 있습니다. 저장 후 되돌리세요."
            : action.kind === "insert"
              ? "저장하지 않은 초안이 있습니다. 저장 후 발화를 추가하세요."
              : action.kind === "restore" ||
                  action.kind === "restore_batch" ||
                  action.kind === "restore_duplicate"
                ? "저장하지 않은 초안이 있습니다. 저장 후 복원하세요."
                : action.kind === "deduplicate"
                  ? "저장하지 않은 초안이 있습니다. 저장 후 중복을 검토하세요."
                  : action.kind === "delete"
                    ? "저장하지 않은 초안이 있습니다. 저장 후 삭제하세요."
                    : "저장하지 않은 초안이 있습니다. 저장 후 분할·병합하세요.",
        );
    }
    const next =
      latest.current.segments[
        latest.current.segments.findIndex((s) => s.id === segment?.id) + 1
      ];
    if (action.kind === "merge" && !next)
      throw new Error("다음 발화가 없습니다.");
    const common = { structure_revision: transcript.structure_revision || 0 };
    const data =
      action.kind === "split"
        ? {
            ...common,
            segment_id: segment!.id,
            revision: segment!.revision,
            text_offset: action.text_offset,
            split_ms: action.split_ms,
          }
        : action.kind === "merge"
          ? {
              ...common,
              left_id: segment!.id,
              right_id: next!.id,
              left_revision: segment!.revision,
              right_revision: next!.revision,
              separator: action.separator,
              speaker: action.speaker,
            }
          : action.kind === "insert" ||
              action.kind === "restore" ||
              action.kind === "restore_batch" ||
              action.kind === "deduplicate" ||
              action.kind === "restore_duplicate"
            ? { ...action.data }
            : action.kind === "delete"
              ? {
                  ...common,
                  segment_id: segment!.id,
                  revision: segment!.revision,
                }
              : { ...common, target_event_id: action.event_id };
    const key = JSON.stringify({ kind: action.kind, ...data });
    if (pendingStructure.current.key !== key)
      pendingStructure.current = {
        key,
        id:
          action.kind === "insert"
            ? action.data.request_id
            : crypto.randomUUID(),
      };
    structureLock.current = true;
    setStructureBusy(true);
    setError("");
    audioPlayback.current?.stop();
    try {
      const result =
        action.kind === "split"
          ? await api.splitSegment(context, {
              ...data,
              request_id: pendingStructure.current.id,
            } as Parameters<typeof api.splitSegment>[1])
          : action.kind === "merge"
            ? await api.mergeSegments(context, {
                ...data,
                request_id: pendingStructure.current.id,
              } as Parameters<typeof api.mergeSegments>[1])
            : action.kind === "insert"
              ? await api.insertSegment(context, {
                  ...data,
                  request_id: pendingStructure.current.id,
                } as Parameters<typeof api.insertSegment>[1])
              : action.kind === "restore_batch"
                ? await api.restoreSegments(context, {
                    ...data,
                    request_id: pendingStructure.current.id,
                  } as Parameters<typeof api.restoreSegments>[1])
                : action.kind === "deduplicate"
                  ? await api.resolveDuplicate(context, {
                      ...action.data,
                      request_id: pendingStructure.current.id,
                    })
                  : action.kind === "restore_duplicate"
                    ? await api.restoreDuplicate(context, {
                        ...action.data,
                        request_id: pendingStructure.current.id,
                      })
                    : action.kind === "restore"
                      ? await api.restoreSegment(context, {
                          ...data,
                          request_id: pendingStructure.current.id,
                        } as Parameters<typeof api.restoreSegment>[1])
                      : action.kind === "delete"
                        ? await api.deleteSegment(context, {
                            ...data,
                            request_id: pendingStructure.current.id,
                          } as Parameters<typeof api.deleteSegment>[1])
                        : await (
                            action.kind === "redo"
                              ? api.redoStructure
                              : api.undoStructure
                          )(context, {
                            ...data,
                            request_id: pendingStructure.current.id,
                          } as Parameters<typeof api.undoStructure>[1]);
      if (action.kind === "insert") {
        try {
          localStorage.removeItem(manualAdditionKey(draftScope));
        } catch {}
      }
      latest.current = result.transcript;
      setTranscript(result.transcript);
      setSelected(result.selected_segment_id);
      setDirtyIds(new Set());
      setDownloadLink(null);
      pendingStructure.current = { key: "", id: "" };
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && onReload) {
        setError(
          "발화가 변경됐습니다. 저장본을 다시 불러왔으며 초안은 유지합니다.",
        );
        try {
          await onReload();
        } catch {
          /* Preserve the original error and local drafts. */
        }
      }
      throw e;
    } finally {
      structureLock.current = false;
      setStructureBusy(false);
    }
  }
  useEffect(
    () => () => {
      if (downloadLink) URL.revokeObjectURL(downloadLink.url);
    },
    [downloadLink?.url],
  );
  async function download(format: "txt" | "csv" | "json") {
    setError("");
    try {
      const dirty =
        writable &&
        (dirtyIds.size > 0 ||
          transcript.segments.some((s) => {
            try {
              const saved = JSON.parse(
                localStorage.getItem(`sciencetalk-v2-${draftScope}-${s.id}`) ||
                  "null",
              );
              return saved && draftChanged(saved, s);
            } catch {
              return false;
            }
          }));
      if (dirty) {
        setError("저장하지 않은 초안이 있습니다. 저장 후 내보내세요.");
        return;
      }
      const receipt = context
        ? await api.downloadRun(context, format)
        : await api.download(format);
      if (receipt)
        setDownloadLink({ ...receipt, format: format.toUpperCase() });
    } catch (e) {
      setError(e instanceof Error ? e.message : "내보내기 실패");
    }
  }
  const visible = transcript.segments.filter(
    (s) =>
      filter === "all" ||
      (filter === "disagreement"
        ? s.agreement === "DISAGREEMENT"
        : s.status !== "REVIEWED"),
  );
  const currentVisible = visible.some(
    (segment) => segment.id === playback.segmentId,
  );
  useEffect(() => {
    const list = segmentList.current;
    const row = playback.segmentId
      ? segmentRows.current.get(playback.segmentId)
      : null;
    if (followPlayback && list && row) followTranscriptRow(list, row);
  }, [playback.segmentId, followPlayback, filter, currentVisible]);
  return (
    <>
      <div className="page-heading editor-heading">
        <div>
          <h1>전사 검토</h1>
          <p>{transcript.title}</p>
        </div>
        <button className="button secondary" onClick={onClose}>
          <X size={17} />
          닫기
        </button>
        {context && onReload && (
          <button
            className="button secondary"
            onClick={() => void onReload().catch((e) => setError(e.message))}
          >
            저장본 새로고침
          </button>
        )}
        {context && writable && (
          <button
            className="button secondary"
            aria-pressed={autoSave}
            onClick={() => setAutoSave(!autoSave)}
          >
            자동 저장 {autoSave ? "켜짐" : "꺼짐"}
          </button>
        )}
      </div>
      <p className="sample-note">
        {context
          ? transcript.mode === "mock"
            ? "합성 전사문 · 실제 음성 인식 결과 아님 · 시각은 모의 구간"
            : "Cloudflare 실제 전사 · 단일 제공자 · 연구자 검토 필요"
          : "합성 전사문 · 원본 음성 없음"}
      </p>
      {context && (
        <StudyTimingPanel
          key={`timing-${context.project_id}-${context.job_id}-${context.run_id}`}
          context={context}
        />
      )}
      {context && (
        <SnapshotPanel
          key={`snapshots-${context.project_id}-${context.job_id}-${context.run_id}`}
          context={context}
          transcript={transcript}
          onCreate={writable ? preserveSnapshot : undefined}
          disabled={structureBusy || dirtyIds.size > 0}
        />
      )}
      {context && transcript.source && (
        <ValidationPipelinePanel
          context={context}
          transcript={transcript}
          disabled={structureBusy || dirtyIds.size > 0}
          onNavigate={(id) => {
            if (!structureBusy && !dirtyIds.size) {
              setFilter("all");
              setSelected(id);
              setAnalysisTarget({ id });
              setFollowPlayback(false);
            }
          }}
          onPlay={(range) => {
            if (!structureBusy && !dirtyIds.size)
              audioPlayback.current?.playRange(range);
          }}
        />
      )}
      {context && transcript.source && (
        <ScienceTermsPanel
          key={`science:${context.project_id}:${context.job_id}:${context.run_id}:${transcript.structure_revision || 0}:${JSON.stringify(transcript.segments.map((s) => [s.id, s.revision]))}`}
          context={context}
          transcript={transcript}
          disabled={structureBusy || dirtyIds.size > 0}
          onNavigate={(id) => {
            if (!structureBusy && !dirtyIds.size) {
              setFilter("all");
              setSelected(id);
              setAnalysisTarget({ id });
              setFollowPlayback(false);
            }
          }}
          onPlay={(range) => {
            if (!structureBusy && !dirtyIds.size)
              audioPlayback.current?.playRange(range);
          }}
        />
      )}
      {context && transcript.source && (
        <TermStatisticsPanel
          key={`terms:${context.project_id}:${context.job_id}:${context.run_id}:${transcript.structure_revision || 0}:${JSON.stringify(transcript.segments.map((s) => [s.id, s.revision]))}`}
          context={context}
          transcript={transcript}
          disabled={structureBusy || dirtyIds.size > 0}
          onNavigate={(id) => {
            if (
              structureBusy ||
              dirtyIds.size > 0 ||
              !transcript.segments.some((s) => s.id === id)
            )
              return;
            setFilter("all");
            setSelected(id);
            setAnalysisTarget({ id });
            setFollowPlayback(false);
          }}
          onPlay={(range) => {
            if (!structureBusy && dirtyIds.size === 0)
              audioPlayback.current?.playRange(range);
          }}
        />
      )}
      {context && transcript.audio && transcript.source && (
        <OriginalAudio
          key={`${context.project_id}-${context.job_id}-${context.run_id}`}
          ref={audioPlayback}
          context={context}
          info={transcript.audio}
          sourceHash={transcript.source.source_sha256}
          selectedSegment={transcript.segments.find((s) => s.id === selected)}
          segments={transcript.segments}
          onPlaybackChange={setPlayback}
        />
      )}
      {context && transcript.audio && (
        <AudioMetadata audio={transcript.audio} />
      )}
      <div className="editor-toolbar">
        <div>
          <FileText size={18} />
          <strong>
            {context
              ? transcript.mode === "mock"
                ? "체험 전사문"
                : "실제 전사문"
              : "샘플 전사문"}
          </strong>
          <span className="muted">{transcript.segments.length}개 구간</span>
        </div>
        <div className="export-controls">
          <span>저장본 내보내기</span>
          {(["txt", "csv", "json"] as const).map((format) => (
            <button
              key={format}
              className="button export"
              onClick={() => void download(format)}
            >
              <Download size={14} />
              {format.toUpperCase()}
            </button>
          ))}
        </div>
      </div>
      {context && transcript.audio && transcript.source && (
        <AudioCoveragePanel
          key={`coverage:${context.project_id}:${context.job_id}:${context.run_id}:${transcript.structure_revision || 0}:${transcript.segments.reduce((sum, s) => sum + s.revision, 0)}`}
          context={context}
          transcript={transcript}
          draftScope={draftScope}
          disabled={structureBusy || dirtyIds.size > 0}
          onPlay={(range) => audioPlayback.current?.playRange(range)}
          onAdd={
            writable
              ? (data) => changeStructure({ kind: "insert", data })
              : undefined
          }
        />
      )}
      {context && transcript.source && (
        <DuplicateReviewPanel
          key={`duplicates:${context.run_id}:${transcript.structure_revision || 0}:${transcript.segments.map((s) => `${s.id}:${s.revision}`).join("|")}`}
          context={context}
          transcript={transcript}
          disabled={structureBusy || dirtyIds.size > 0}
          onResolve={
            writable
              ? (data) => changeStructure({ kind: "deduplicate", data })
              : undefined
          }
          onRestore={
            writable
              ? (data) => changeStructure({ kind: "restore_duplicate", data })
              : undefined
          }
          onPlay={(range) => audioPlayback.current?.playRange(range)}
        />
      )}
      {context && (
        <DeletedUtterancesPanel
          key={`deleted:${context.run_id}:${transcript.structure_revision || 0}:${transcript.segments.reduce((sum, s) => sum + s.revision, 0)}`}
          context={context}
          transcript={transcript}
          disabled={structureBusy || dirtyIds.size > 0}
          onRestore={
            writable
              ? (data) => changeStructure({ kind: "restore", data })
              : undefined
          }
          onRestoreBatch={
            writable
              ? (data) => changeStructure({ kind: "restore_batch", data })
              : undefined
          }
          onPlay={(range) => audioPlayback.current?.playRange(range)}
        />
      )}
      {context && (
        <>
          <StructureUndoControl
            key={`${transcript.structure_revision || 0}:${transcript.structure_undo?.event_id || "none"}`}
            candidate={transcript.structure_undo}
            segments={transcript.segments}
            disabled={!writable || structureBusy || dirtyIds.size > 0}
            onUndo={(id) => changeStructure({ kind: "undo", event_id: id })}
          />
          <StructureRedoControl
            key={`redo:${transcript.structure_revision || 0}:${transcript.structure_redo?.event_id || "none"}`}
            candidate={transcript.structure_redo}
            segments={transcript.segments}
            disabled={!writable || structureBusy || dirtyIds.size > 0}
            onRedo={(id) => changeStructure({ kind: "redo", event_id: id })}
          />
        </>
      )}
      {downloadLink && (
        <p role="status">
          <a href={downloadLink.url} download={downloadLink.filename}>
            {downloadLink.format} 파일 받기
          </a>
        </p>
      )}
      {orphanDrafts.length > 0 && (
        <details className="settings-card">
          <summary>목록에서 제외된 발화 초안 {orphanDrafts.length}개</summary>
          <p className="muted">
            다른 창에서 분할·병합된 발화의 초안입니다. 새 발화에 자동 적용하지
            않습니다.
          </p>
          {orphanDrafts.slice(0, 20).map((item) => (
            <article key={item.id}>
              <strong>{item.id}</strong>
              <pre className="orphan-draft">{item.draft.text}</pre>
            </article>
          ))}
          <button
            className="button secondary"
            onClick={() =>
              setDownloadLink({
                url: URL.createObjectURL(
                  new Blob([JSON.stringify(orphanDrafts, null, 2)], {
                    type: "application/json",
                  }),
                ),
                filename: "sciencetalk-retired-drafts.json",
                format: "초안 JSON",
              })
            }
          >
            보관 초안 JSON 준비
          </button>
        </details>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <ReviewSummary
        segments={transcript.segments}
        durationSeconds={transcript.audio?.duration_seconds}
      />
      <div className="editor-layout">
        <section className="segments-panel">
          {context && transcript.audio && (
            <div className="transcript-follow-tools">
              <button
                className={`button secondary ${followPlayback ? "active" : ""}`}
                aria-pressed={followPlayback}
                onClick={() => setFollowPlayback(!followPlayback)}
              >
                재생 따라가기
              </button>
              {playback.segmentId && !currentVisible && (
                <>
                  <span>현재 발화가 필터에 가려져 있습니다.</span>
                  <button
                    className="button text-button"
                    onClick={() => {
                      setFilter("all");
                      setFollowPlayback(true);
                    }}
                  >
                    전체에서 보기
                  </button>
                </>
              )}
            </div>
          )}
          <div className="segment-filters">
            {[
              ["all", "전체 발화"],
              ["disagreement", "모델 불일치"],
              ["unreviewed", "미확인"],
            ]
              .filter(([id]) => !context || id !== "disagreement")
              .map(([id, label]) => (
                <button
                  key={id}
                  className={filter === id ? "active" : ""}
                  onClick={() => setFilter(id)}
                >
                  {label}
                </button>
              ))}
          </div>
          <div
            className="segment-list"
            ref={segmentList}
            role="region"
            aria-label="전사문 목록"
            tabIndex={0}
            onWheelCapture={() => setFollowPlayback(false)}
            onTouchMoveCapture={() => setFollowPlayback(false)}
            onPointerDown={(event) => {
              if (event.target === event.currentTarget)
                setFollowPlayback(false);
            }}
            onKeyDown={(event) => {
              if (
                [
                  "ArrowUp",
                  "ArrowDown",
                  "PageUp",
                  "PageDown",
                  "Home",
                  "End",
                ].includes(event.key) ||
                (event.key === " " && event.target === event.currentTarget)
              )
                setFollowPlayback(false);
            }}
          >
            {visible.map((s, i) => (
              <button
                key={s.id}
                ref={(element) => {
                  if (element) segmentRows.current.set(s.id, element);
                  else segmentRows.current.delete(s.id);
                }}
                className={`segment-row ${selected === s.id ? "selected" : ""} ${playback.segmentId === s.id ? "audio-current" : ""} ${playback.segmentId === s.id && playback.playing ? "playing" : ""}`}
                aria-current={playback.segmentId === s.id ? "true" : undefined}
                onClick={() => {
                  if (structureBusy) return;
                  setSelected(s.id);
                  audioPlayback.current?.playSegment(s);
                }}
              >
                <div className="segment-meta">
                  <span className={`speaker-avatar avatar-${i % 3}`}>
                    {s.speaker.slice(-1)}
                  </span>
                  <strong>{s.speaker}</strong>
                  <time>{time(s.start_ms)}</time>
                  {context && transcript.audio && (
                    <span className="segment-audio-hint">
                      {playback.segmentId === s.id
                        ? playback.playing
                          ? "재생 중"
                          : "현재 위치"
                        : s.start_ms === null || s.end_ms === null
                          ? "시간 미상"
                          : s.timestamp_source === "chunk"
                            ? "조각 듣기"
                            : "구간 듣기"}
                    </span>
                  )}
                  <span
                    className={`tag ${s.status === "REVIEWED" ? "green" : s.agreement === "DISAGREEMENT" ? "amber" : ""}`}
                  >
                    {s.status === "REVIEWED"
                      ? "확인 완료"
                      : s.status === "UNRESOLVED"
                        ? "확인 불가"
                        : s.agreement === "DISAGREEMENT"
                          ? "검토 필요"
                          : s.agreement === "SINGLE_PROVIDER"
                            ? "미확인"
                            : s.agreement === "HUMAN_ADDED"
                              ? "직접 추가"
                              : "AI 합의"}
                  </span>
                </div>
                <p>{s.text}</p>
              </button>
            ))}
            {visible.length === 0 && (
              <div className="empty-inline">
                이 조건에 해당하는 발화가 없습니다.
              </div>
            )}
          </div>
        </section>
        {segment && (
          <EditPanel
            key={segment.id}
            draftScope={draftScope}
            segment={segment}
            context={context}
            writable={writable && !structureBusy}
            canDelete={writable}
            structurePending={structureBusy}
            nextSegment={
              transcript.segments[
                transcript.segments.findIndex((s) => s.id === segment.id) + 1
              ]
            }
            onStructure={changeStructure}
            position={() => audioPlayback.current?.position() ?? null}
            autoSave={autoSave}
            durationMs={
              transcript.audio
                ? Math.floor(transcript.audio.duration_seconds * 1000)
                : undefined
            }
            onReload={onReload}
            onDirty={(dirty) =>
              setDirtyIds((previous) => {
                const next = new Set(previous);
                if (dirty) next.add(segment.id);
                else next.delete(segment.id);
                return next;
              })
            }
            onSaved={(updated) => {
              if (
                (latest.current.segments.find((s) => s.id === updated.id)
                  ?.revision || 0) > updated.revision
              )
                return;
              setError("");
              const next = {
                ...latest.current,
                segments: latest.current.segments.map((s) =>
                  s.id === updated.id ? updated : s,
                ),
              };
              latest.current = next;
              setTranscript(next);
            }}
          />
        )}
      </div>
      {context && (
        <RunHistory
          context={context}
          version={`${transcript.structure_revision || 0}:${transcript.segments.reduce((sum, s) => sum + s.revision, 0)}`}
        />
      )}
    </>
  );
}
