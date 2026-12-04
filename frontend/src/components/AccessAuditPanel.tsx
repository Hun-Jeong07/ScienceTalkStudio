import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { AccessEvent, AccessPage, AuditView } from "../types/access-audit";

const actions: Record<string, string> = {
  PENDING: "요청 시작",
  UNMATCHED: "등록되지 않은 경로",
  EXPORT: "내보내기",
  AUDIO_READ: "음성 조회",
  ADMINISTRATION: "관리 작업",
  REVIEW_READ: "전사문 조회",
  REVIEW_WRITE: "전사문 수정",
  ANALYSIS: "분석",
  SNAPSHOT: "보존본",
  STUDY: "검토 시간",
  RETENTION: "보존·삭제 요청",
  ASR: "전사 작업·결과",
  UPLOAD: "음성 작업",
  PROJECT: "프로젝트",
  WORK_LIST: "작업 목록",
  SESSION: "계정 확인",
  CATALOG: "용어 자료",
  SYSTEM: "시스템",
};
const base: AccessEvent = {
  seq: 1,
  event_id: "00000000-0000-4000-8000-000000000001",
  started: 1796342400,
  expires: 1796947200,
  finished: 1796342401,
  method: "GET",
  stage: "HEADERS",
  action: "REVIEW_READ",
  actor_ref: "a".repeat(64),
  role: "researcher",
  approved: 1,
  project_ref: "b".repeat(64),
  job_ref: null,
  run_ref: null,
  status: 200,
};
const examples: AccessEvent[] = [
  base,
  {
    ...base,
    seq: 2,
    event_id: "00000000-0000-4000-8000-000000000002",
    action: "PROJECT",
    status: 404,
  },
  {
    ...base,
    seq: 3,
    event_id: "00000000-0000-4000-8000-000000000003",
    stage: "STARTED",
    action: "PENDING",
    finished: null,
    status: null,
  },
];
const filters: { id: AuditView; label: string }[] = [
  { id: "all", label: "전체" },
  { id: "denied", label: "거절·찾을 수 없음" },
  { id: "errors", label: "서버 오류" },
  { id: "pending", label: "응답 미확인" },
];

export default function AccessAuditPanel({
  scope = "mine",
}: {
  scope?: "mine" | "admin";
}) {
  const [open, setOpen] = useState(false),
    [sample, setSample] = useState(false);
  const [page, setPage] = useState<AccessPage | null>(null),
    [rows, setRows] = useState<AccessEvent[]>([]);
  const [view, setView] = useState<AuditView>("all");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), [scope]);
  async function load(next = false, filter = view) {
    if (controller.current) return;
    const current = new AbortController();
    controller.current = current;
    setBusy(true);
    setError("");
    setSample(false);
    if (!next) {
      setRows([]);
      setPage(null);
    }
    try {
      const data = await api.accessAudit(
        scope,
        filter,
        next ? page?.next_cursor || "" : "",
        current.signal,
      );
      if (current.signal.aborted) return;
      setPage(data);
      setRows((previous) => [
        ...new Map(
          [...(next ? previous : []), ...data.items].map((row) => [
            row.event_id,
            row,
          ]),
        ).values(),
      ]);
    } catch (e) {
      if (!current.signal.aborted) {
        setRows([]);
        setPage(null);
        setError(
          e instanceof Error ? e.message : "접근 기록을 불러올 수 없습니다.",
        );
      }
    } finally {
      if (controller.current === current) {
        controller.current = null;
        if (!current.signal.aborted) setBusy(false);
      }
    }
  }
  const shown = sample
    ? examples.filter(
        (row) =>
          view === "all" ||
          (view === "denied" && [401, 403, 404].includes(row.status || 0)) ||
          (view === "errors" && (row.status || 0) >= 500) ||
          (view === "pending" && row.stage === "STARTED"),
      )
    : rows;
  return (
    <section className="access-audit-panel">
      <button
        className="button secondary"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          if (!open && !page && !sample) void load();
        }}
      >
        {scope === "admin" ? "접근 기록" : "내 접근 기록"}
      </button>
      {open && (
        <div className="access-audit-body">
          {page && (
            <p className="muted">
              {page.policy.enabled
                ? `접근 기록 수집 켜짐 · ${page.policy.retention_days}일 보존`
                : "접근 기록 수집 꺼짐 · 설정 변경 없음"}
            </p>
          )}
          {sample && (
            <p className="sample-note">
              합성 예시 · 실제 접근 기록 아님 · 수집 설정은 바꾸지 않습니다.
            </p>
          )}
          {page?.policy.last_error && (
            <p role="alert" className="error">
              기록 저장에 문제가 감지됐습니다. 응답 미확인 목록과 서버 상태를
              확인하세요.
            </p>
          )}
          <div className="access-audit-controls">
            <label className="field">
              접근 기록 필터
              <select
                value={view}
                disabled={busy}
                onChange={(e) => {
                  const next = e.target.value as AuditView;
                  setView(next);
                  if (!sample) void load(false, next);
                }}
              >
                {filters.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => void load()}
            >
              기록 새로고침
            </button>
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => {
                setSample(true);
                setRows([]);
                setPage(null);
                setError("");
              }}
            >
              합성 예시 보기
            </button>
          </div>
          <p className="muted">
            전사 내용·파일명·이메일·토큰·IP는 기록하지 않습니다. 서버 응답
            기록은 다운로드 완료를 뜻하지 않습니다.
          </p>
          {busy && <p role="status">접근 기록 확인 중…</p>}
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          {!busy && !error && !shown.length && (
            <p>표시할 접근 기록이 없습니다.</p>
          )}
          <ul className="access-audit-list">
            {shown.map((row) => (
              <li key={row.event_id}>
                <strong>{actions[row.action] || "기타 요청"}</strong>
                <span>
                  {row.method} ·{" "}
                  {row.status ? `HTTP ${row.status}` : "응답 미확인"} ·{" "}
                  {new Date(row.started * 1000).toLocaleString("ko-KR")}
                </span>
                <span>
                  {scope === "mine"
                    ? "본인"
                    : row.actor_ref
                      ? `계정 ${row.actor_ref.slice(0, 12)}`
                      : "계정 미확인"}
                  {row.project_ref
                    ? ` · 대상 ${row.project_ref.slice(0, 12)}`
                    : ""}
                </span>
                <span>
                  보존 기한{" "}
                  {new Date(row.expires * 1000).toLocaleString("ko-KR")}
                </span>
              </li>
            ))}
          </ul>
          {!sample && page?.next_cursor && (
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => void load(true)}
            >
              기록 더 불러오기
            </button>
          )}
        </div>
      )}
    </section>
  );
}
