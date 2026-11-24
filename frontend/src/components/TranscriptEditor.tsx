import { useState } from "react";
import { Check, CircleAlert, Download, FileText, Save, X } from "lucide-react";
import type { Segment, SegmentDraft, Transcript } from "../types";
import { api } from "../services/api";

export function time(ms: number) {
  return `${Math.floor(ms / 60000)
    .toString()
    .padStart(2, "0")}:${Math.floor((ms / 1000) % 60)
    .toString()
    .padStart(2, "0")}`;
}

function EditPanel({
  segment,
  onSaved,
}: {
  segment: Segment;
  onSaved: (segment: Segment) => void;
}) {
  const draftKey = `sciencetalk-draft-${segment.id}`;
  const [draft, setDraft] = useState<SegmentDraft>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(draftKey) || "null");
      if (saved?.revision === segment.revision) return saved;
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
  function change(next: Partial<SegmentDraft>) {
    const updated = { ...draft, ...next };
    setDraft(updated);
    try {
      localStorage.setItem(draftKey, JSON.stringify(updated));
      setMessage("이 브라우저에 초안 보관 중 · 서버 저장 필요");
    } catch {
      setMessage("브라우저 초안을 보관할 수 없습니다. 서버에 저장하세요.");
    }
  }
  async function save(status = draft.status) {
    setBusy(true);
    setMessage("저장 중…");
    try {
      const result = await api.save(segment.id, { ...draft, status });
      onSaved(result);
      setDraft({
        text: result.text,
        speaker: result.speaker,
        status: result.status,
        revision: result.revision,
      });
      localStorage.removeItem(draftKey);
      setMessage("로컬 서버에 저장 완료");
    } catch (error) {
      setMessage(
        error instanceof Error
          ? error.message
          : "저장 실패 · 초안은 이 브라우저에 남아 있습니다.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <aside className="edit-panel" aria-label="발화 검토">
      <div className="panel-heading">
        <span className="eyebrow">RESEARCHER REVIEW</span>
        <span className="tiny-pill">
          {time(segment.start_ms)}–{time(segment.end_ms)}
        </span>
      </div>
      <h3>원문을 비교하고 검토하세요</h3>
      <p className="muted small">
        세 후보는 합성 데이터입니다. 다수결 후보가 정확한 전사를 의미하지
        않습니다.
      </p>
      <div className="candidates">
        {segment.candidates.map((c, i) => (
          <div className="candidate" key={c.provider}>
            <span>
              <i className={`provider-dot provider-${i}`} />
              {c.provider}
              <small>MOCK</small>
            </span>
            <p>{c.text}</p>
          </div>
        ))}
      </div>
      <label className="field">
        화자
        <input
          maxLength={30}
          value={draft.speaker}
          onChange={(e) => change({ speaker: e.target.value })}
        />
      </label>
      <label className="field">
        연구자 전사문
        <textarea
          rows={4}
          maxLength={5000}
          value={draft.text}
          onChange={(e) => change({ text: e.target.value })}
        />
      </label>
      <label className="field">
        검토 상태
        <select
          value={draft.status}
          onChange={(e) =>
            change({ status: e.target.value as SegmentDraft["status"] })
          }
        >
          <option value="NEEDS_REVIEW">검토 전</option>
          <option value="REVIEWED">연구자 확인 완료</option>
          <option value="UNRESOLVED">확인 불가능</option>
        </select>
      </label>
      <div className="edit-actions">
        <button
          className="button secondary"
          disabled={busy || !draft.speaker.trim()}
          onClick={() => void save()}
        >
          <Save size={16} />
          저장
        </button>
        <button
          className="button primary"
          disabled={busy || !draft.speaker.trim()}
          onClick={() => void save("REVIEWED")}
        >
          <Check size={17} />
          확인 완료
        </button>
      </div>
      <p className="save-message" role="status">
        {message || `서버 저장본 · 수정 버전 ${segment.revision}`}
      </p>
    </aside>
  );
}

export default function TranscriptEditor({
  transcript,
  setTranscript,
  onClose,
}: {
  transcript: Transcript;
  setTranscript: (t: Transcript) => void;
  onClose: () => void;
}) {
  const [selected, setSelected] = useState(transcript.segments[0].id);
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const segment = transcript.segments.find((s) => s.id === selected)!;
  const reviewed = transcript.segments.filter(
    (s) => s.status === "REVIEWED",
  ).length;
  const visible = transcript.segments.filter(
    (s) =>
      filter === "all" ||
      (filter === "disagreement"
        ? s.agreement === "DISAGREEMENT"
        : s.status !== "REVIEWED"),
  );
  return (
    <>
      <div className="page-heading editor-heading">
        <div>
          <div className="eyebrow">TRANSCRIPT WORKSPACE · MOCK</div>
          <h1>전사 검토실</h1>
          <p>{transcript.title}</p>
        </div>
        <button className="button secondary" onClick={onClose}>
          <X size={17} />
          검토실 닫기
        </button>
      </div>
      <div className="editor-notice">
        <CircleAlert size={18} />
        <span>
          합성 전사문 체험입니다. 연결된 원본 음성이 없어 재생 기능은 제공하지
          않습니다. 실제 녹음은 전송되지 않습니다.
        </span>
      </div>
      <div className="editor-toolbar">
        <div>
          <FileText size={18} />
          <strong>샘플 전사문</strong>
          <span className="muted">36초 · 6개 구간 · 합성 화자 3명</span>
        </div>
        <div className="export-controls">
          <span>내보내기</span>
          {(["txt", "csv", "json"] as const).map((format) => (
            <button
              key={format}
              className="button export"
              onClick={() =>
                void api.download(format).catch((e) => setError(e.message))
              }
            >
              <Download size={14} />
              {format.toUpperCase()}
            </button>
          ))}
        </div>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="review-progress">
        <span>
          연구자 확인 <strong>{reviewed}/6</strong>
        </span>
        <progress aria-label="연구자 확인율" value={reviewed} max={6} />
        <span>{Math.round((reviewed / 6) * 100)}%</span>
      </div>
      <div className="editor-layout">
        <section className="segments-panel">
          <div className="segment-filters">
            {[
              ["all", "전체 발화"],
              ["disagreement", "모델 불일치"],
              ["unreviewed", "미확인"],
            ].map(([id, label]) => (
              <button
                key={id}
                className={filter === id ? "active" : ""}
                onClick={() => setFilter(id)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="segment-list">
            {visible.map((s, i) => (
              <button
                key={s.id}
                className={`segment-row ${selected === s.id ? "selected" : ""}`}
                onClick={() => setSelected(s.id)}
              >
                <div className="segment-meta">
                  <span className={`speaker-avatar avatar-${i % 3}`}>
                    {s.speaker.slice(-1)}
                  </span>
                  <strong>{s.speaker}</strong>
                  <time>{time(s.start_ms)}</time>
                  <span
                    className={`tag ${s.status === "REVIEWED" ? "green" : s.agreement === "DISAGREEMENT" ? "amber" : ""}`}
                  >
                    {s.status === "REVIEWED"
                      ? "연구자 확인"
                      : s.agreement === "DISAGREEMENT"
                        ? "불일치 · 검토 필요"
                        : "자동 합의 후보"}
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
          <p className="segment-footnote">
            과학적으로 틀린 설명도 연구 자료입니다. 학생의 발화를 그대로
            보존하세요.
          </p>
        </section>
        <EditPanel
          key={segment.id}
          segment={segment}
          onSaved={(updated) =>
            setTranscript({
              ...transcript,
              segments: transcript.segments.map((s) =>
                s.id === updated.id ? updated : s,
              ),
            })
          }
        />
      </div>
    </>
  );
}
