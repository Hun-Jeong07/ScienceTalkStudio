import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../../services/api";
import type { WorkPage, WorkRow } from "../../types/dashboard";
import type { ReviewContext } from "../../types";

const statuses: Record<string, string> = {
  UPLOADING: "업로드 중",
  VALIDATING: "음성 확인 중",
  READY: "음성 준비 완료",
  QUEUED: "전사 대기",
  RUNNING: "전사 중",
  SUCCEEDED: "전사 완료",
  PARTIAL: "일부 전사 완료",
  FAILED: "실패",
  CANCELLED: "취소",
  EXPIRED: "업로드 만료",
};
const reviews: Record<NonNullable<WorkRow["review"]>["state"], string> = {
  REVIEWED: "검토 완료",
  NEEDS_REVIEW: "검토 필요",
  UNAVAILABLE: "검토 상태 확인 불가",
  NOT_AVAILABLE: "편집 결과 없음",
};
type Filter = "recent" | "completed" | "needs_review" | "reviewed";
const filters: { id: Filter; label: string }[] = [
  { id: "recent", label: "최근 작업" },
  { id: "completed", label: "전사 완료" },
  { id: "needs_review", label: "검토 필요" },
  { id: "reviewed", label: "검토 완료" },
];
export default function WorkDashboard({
  archived,
  onOpenReview,
  onOpenJobs,
}: {
  archived: boolean;
  onOpenReview: (context: ReviewContext) => void;
  onOpenJobs: (projectId: string, jobId: string, runId: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<WorkRow[]>([]);
  const [page, setPage] = useState<WorkPage | null>(null);
  const [filter, setFilter] = useState<Filter>("recent");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [visible, setVisible] = useState(10);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), [archived]);

  async function load(reset = false) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    if (reset) {
      setRows([]);
      setPage(null);
      setVisible(10);
    }
    try {
      const data = await api.dashboardWork(
        archived,
        reset ? "" : page?.next_cursor || "",
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setPage(data);
      setRows((previous) => {
        const map = new Map(
          (reset ? [] : previous).map((row) => [row.id, row]),
        );
        for (const row of data.items) map.set(row.id, row);
        return [...map.values()];
      });
    } catch (e) {
      if (!controller.signal.aborted) {
        if (e instanceof ApiError && [401, 403, 404, 409].includes(e.status)) {
          setRows([]);
          setPage(null);
        }
        setError(e instanceof Error ? e.message : "작업을 불러올 수 없습니다.");
      }
    } finally {
      if (active.current === controller) {
        active.current = null;
        if (!controller.signal.aborted) setBusy(false);
      }
    }
  }
  const filtered = rows
    .filter((row) => {
      if (
        filter === "completed" &&
        !(row.kind === "run" && row.status === "SUCCEEDED")
      )
        return false;
      if (filter === "needs_review" && row.review?.state !== "NEEDS_REVIEW")
        return false;
      if (filter === "reviewed" && row.review?.state !== "REVIEWED")
        return false;
      return `${row.project_title} ${row.file_name}`
        .toLocaleLowerCase()
        .includes(query.toLocaleLowerCase());
    })
    .sort(
      (a, b) =>
        Date.parse(b.created_at) - Date.parse(a.created_at) ||
        b.id.localeCompare(a.id),
    );
  const unavailable = rows.filter(
    (row) => row.review?.state === "UNAVAILABLE",
  ).length;
  return (
    <section className="work-dashboard" aria-label="프로젝트 간 작업 목록">
      <button
        className="button secondary"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          if (!open && !page && !busy) void load(true);
        }}
      >
        작업 모아보기
      </button>
      {open && (
        <div className="work-dashboard-body">
          <div className="work-dashboard-controls">
            <div className="project-tabs" aria-label="작업 보기">
              {filters.map((item) => (
                <button
                  key={item.id}
                  aria-pressed={filter === item.id}
                  onClick={() => {
                    setFilter(item.id);
                    setVisible(10);
                  }}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <label className="field">
              작업 검색
              <input
                value={query}
                placeholder="프로젝트·파일명"
                maxLength={180}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setVisible(10);
                }}
              />
            </label>
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => void load(true)}
            >
              목록 새로고침
            </button>
          </div>
          {page && (
            <p className="muted" role="status">
              {page.scope.project_count}개 {archived ? "보관 " : ""}프로젝트 ·
              불러온 작업 {rows.length}개 ·{" "}
              {page.scope.enumeration_complete
                ? "목록 확인 완료"
                : "일부 목록 · 더 불러오면 추가될 수 있습니다."}
            </p>
          )}
          {busy && <p role="status">작업 확인 중…</p>}
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          {unavailable > 0 && (
            <p className="muted">
              검토 상태 확인 불가 {unavailable}건은 검토 필요/완료에 포함하지
              않습니다.
            </p>
          )}
          <p className="muted">
            불러온 범위의 생성 시각순입니다. 전사 완료와 연구자 검토 완료는
            별도입니다.
          </p>
          {!busy && page && !filtered.length && (
            <p>
              {page.scope.enumeration_complete
                ? "해당 작업이 없습니다."
                : "불러온 범위에 해당 작업이 없습니다."}
            </p>
          )}
          <ul className="work-dashboard-list">
            {filtered.slice(0, visible).map((row) => (
              <li key={row.id}>
                <div>
                  <strong>{row.file_name}</strong>
                  <span>
                    {row.project_title}
                    {row.shared ? " · 공유받음" : ""}
                    {row.mode
                      ? row.mode === "mock"
                        ? " · 합성 결과"
                        : " · 실제 전사"
                      : " · 업로드"}
                  </span>
                </div>
                <div>
                  <span>
                    {statuses[row.status] || "상태 확인 필요"}
                    {row.review ? ` · ${reviews[row.review.state]}` : ""}
                  </span>
                  {row.review?.total_segments !== null &&
                    row.review?.total_segments !== undefined && (
                      <span>
                        검토 {row.review.reviewed_segments}/
                        {row.review.total_segments}개 발화
                      </span>
                    )}
                  <time dateTime={row.created_at}>
                    {new Date(row.created_at).toLocaleString("ko-KR")}
                  </time>
                </div>
                <button
                  className="button secondary"
                  onClick={() => {
                    if (row.can_open_review && row.run_id)
                      onOpenReview({
                        project_id: row.project_id,
                        job_id: row.job_id,
                        run_id: row.run_id,
                      });
                    else onOpenJobs(row.project_id, row.job_id, row.run_id);
                  }}
                >
                  {row.can_open_review ? "전사 열기" : "작업 보기"}
                </button>
              </li>
            ))}
          </ul>
          {filtered.length > visible && (
            <button
              className="button secondary"
              onClick={() => setVisible(visible + 10)}
            >
              다음 10개 표시
            </button>
          )}
          {(page?.next_cursor || error) && (
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => void load(!page)}
            >
              작업 더 불러오기
            </button>
          )}
        </div>
      )}
    </section>
  );
}
