import { useEffect, useRef, useState } from "react";
import { api } from "../../services/api";
import type { AppUser } from "../../types";
import {
  metadataKey,
  operationsSummary,
} from "../../services/operations-summary";
import type {
  MetadataKind,
  OperationalRow,
  OperationsDashboard,
  PolicyEvent,
  PolicySnapshot,
  UsagePolicy,
} from "../../types/operations";

const numericFields: {
  key: Exclude<keyof UsagePolicy, "cloudflare_paused">;
  label: string;
  min: number;
}[] = [
  { key: "monthly_budget_krw", label: "월 목표 예산 (원)", min: 0 },
  { key: "daily_calls", label: "계정 일일 전송 한도 (회)", min: 1 },
  { key: "daily_seconds", label: "계정 일일 음성 한도 (초)", min: 1 },
  { key: "monthly_calls", label: "계정 월간 전송 한도 (회)", min: 1 },
  { key: "monthly_seconds", label: "계정 월간 음성 한도 (초)", min: 1 },
  { key: "user_daily_calls", label: "사용자 일일 전송 한도 (회)", min: 1 },
  { key: "user_daily_seconds", label: "사용자 일일 음성 한도 (초)", min: 1 },
  { key: "api_per_minute", label: "사용자 분당 API 요청", min: 30 },
  { key: "analysis_per_minute", label: "사용자 분당 분석 요청", min: 1 },
  { key: "create_per_minute", label: "사용자 분당 작업 생성", min: 1 },
];
const labels: Record<string, string> = {
  UPLOADING: "업로드 중",
  VALIDATING: "검증 중",
  READY: "준비됨",
  EXPIRED: "만료",
  CANCELLED: "취소",
  FAILED: "실패",
  QUEUED: "대기",
  RUNNING: "진행 중",
  SUCCEEDED: "완료",
  PARTIAL: "일부 완료",
  UNKNOWN: "미확인",
  PENDING: "대기",
  SKIPPED: "미연결",
};
const short = (value: string) =>
  value.length > 12 ? value.slice(0, 12) + "…" : value;

function PolicyControls({
  disabled,
  onSaved,
}: {
  disabled: boolean;
  onSaved: () => void;
}) {
  const [snapshot, setSnapshot] = useState<PolicySnapshot | null>(null);
  const [draft, setDraft] = useState<UsagePolicy | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [history, setHistory] = useState<PolicyEvent[]>([]),
    [next, setNext] = useState<number | null>(null);
  const pending = useRef({ key: "", id: "" });
  async function action(work: () => Promise<void>) {
    if (busy || disabled) return;
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "운영 설정을 처리하지 못했습니다.",
      );
    } finally {
      setBusy(false);
    }
  }
  async function load() {
    const data = await api.usagePolicy();
    setSnapshot(data);
    setDraft(data.policy);
  }
  return (
    <details className="settings-card">
      <summary>운영 한도 설정</summary>
      <button
        className="button secondary"
        disabled={disabled || busy}
        onClick={() => void action(load)}
      >
        현재 한도 불러오기
      </button>
      {snapshot && draft && (
        <>
          <p>설정 v{snapshot.revision} · 추가 유료 제공자 비활성</p>
          <p className="muted">
            목표 예산은 실제 청구 상한이 아닙니다. 전송 한도는 이 서버에만
            적용되며 클라우드 요금제를 변경하지 않습니다.
          </p>
          <fieldset disabled={busy || disabled} className="term-options">
            <legend>새 운영 한도</legend>
            <label>
              <input
                type="checkbox"
                checked={draft.cloudflare_paused}
                onChange={(e) =>
                  setDraft({ ...draft, cloudflare_paused: e.target.checked })
                }
              />{" "}
              Cloudflare 새 전송 일시 중지
            </label>
            {numericFields.map(({ key, label, min }) => (
              <label className="field" key={key}>
                {label}
                <input
                  type="number"
                  min={min}
                  max={snapshot.hard_limits[key]}
                  step={1}
                  value={Number.isNaN(draft[key]) ? "" : draft[key]}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      [key]:
                        e.target.value === "" ? NaN : Number(e.target.value),
                    })
                  }
                />
              </label>
            ))}
            <label className="field">
              변경 이유
              <input
                maxLength={300}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            <button
              className="button primary"
              disabled={
                !reason.trim() ||
                numericFields.some(
                  ({ key, min }) =>
                    !Number.isInteger(draft[key]) ||
                    draft[key] < min ||
                    draft[key] > snapshot.hard_limits[key],
                )
              }
              onClick={() =>
                void action(async () => {
                  const data = {
                    expected_revision: snapshot.revision,
                    policy: draft,
                    reason: reason.trim(),
                  };
                  const key = JSON.stringify(data);
                  if (pending.current.key !== key)
                    pending.current = { key, id: crypto.randomUUID() };
                  const receipt = await api.saveUsagePolicy({
                    ...data,
                    request_id: pending.current.id,
                  });
                  setNotice(`운영 한도 v${receipt.revision} 저장 완료`);
                  onSaved();
                  pending.current = { key: "", id: "" };
                  await load();
                  setReason("");
                })
              }
            >
              운영 한도 저장
            </button>
          </fieldset>
          <button
            className="button secondary"
            disabled={busy || disabled}
            onClick={() =>
              void action(async () => {
                const data = await api.usagePolicyHistory();
                setHistory(data.items);
                setNext(data.next_offset);
              })
            }
          >
            운영 한도 변경 이력
          </button>
        </>
      )}
      {history.length > 0 && (
        <ul>
          {history.map((event) => (
            <li key={event.request_id}>
              v{event.revision} · {event.created_at} · {event.actor_uid} ·{" "}
              {event.reason}
              <details>
                <summary>당시 한도</summary>
                <ul>
                  {numericFields.map(({ key, label }) => (
                    <li key={key}>
                      {label}: {event.policy[key]}
                    </li>
                  ))}
                  <li>
                    전송 일시 중지:{" "}
                    {event.policy.cloudflare_paused ? "예" : "아니요"}
                  </li>
                </ul>
              </details>
            </li>
          ))}
        </ul>
      )}
      {next !== null && (
        <button
          className="button secondary"
          disabled={busy || disabled}
          onClick={() =>
            void action(async () => {
              const data = await api.usagePolicyHistory(next);
              setHistory((old) => [...old, ...data.items]);
              setNext(data.next_offset);
            })
          }
        >
          설정 이력 더 보기
        </button>
      )}
      {notice && <p role="status">{notice}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </details>
  );
}

function freshScan() {
  return {
    jobs: new Map<string, OperationalRow>(),
    runs: new Map<string, OperationalRow>(),
    cursors: { jobs: "", runs: "" },
    done: { jobs: false, runs: false },
    scanned: 0,
    started_at: new Date().toISOString(),
    ended_at: "",
  };
}
export default function OperationsPanel({
  users,
}: {
  users?: Pick<AppUser, "uid" | "display_name">[];
}) {
  const userNames = new Map(
    (users || []).map((user) => [user.uid, user.display_name]),
  );
  const [month, setMonth] = useState(() =>
    new Date().toISOString().slice(0, 7),
  );
  const [dashboard, setDashboard] = useState<OperationsDashboard | null>(null);
  const scan = useRef(freshScan());
  const [rows, setRows] = useState<{
    jobs: OperationalRow[];
    runs: OperationalRow[];
  }>({ jobs: [], runs: [] });
  const [progress, setProgress] = useState({
    loaded: false,
    scanned: 0,
    complete: false,
  });
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [filter, setFilter] = useState("all"),
    [shown, setShown] = useState(20);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function collect(reset: boolean) {
    if (busy) return;
    const request = new AbortController();
    controller.current?.abort();
    controller.current = request;
    if (reset) {
      setDashboard(null);
      scan.current = freshScan();
      setRows({ jobs: [], runs: [] });
      setProgress({ loaded: false, scanned: 0, complete: false });
      setShown(20);
    }
    setBusy(true);
    setError("");
    try {
      const info = await api.operations(month, request.signal);
      if (request.signal.aborted) return;
      if (info.month !== month || info.timezone !== "UTC")
        throw new Error("조회 월이 다른 응답입니다. 다시 불러오세요.");
      setDashboard(info);
      // At most 40 metadata requests per click; continuation retains cursors and deduplicates rows.
      for (
        let batch = 0;
        batch < 20 && !(scan.current.done.jobs && scan.current.done.runs);
        batch++
      ) {
        const kinds = (["jobs", "runs"] as MetadataKind[]).filter(
          (kind) => !scan.current.done[kind],
        );
        const pages = await Promise.all(
          kinds.map((kind) =>
            api.operationsPage(
              kind,
              scan.current.cursors[kind],
              request.signal,
            ),
          ),
        );
        if (request.signal.aborted) return;
        pages.forEach((page, i) => {
          const kind = kinds[i];
          if (
            page.kind !== kind ||
            page.scope !== "stored_metadata_by_document_path" ||
            page.atomic_snapshot !== false ||
            (page.next_cursor &&
              page.next_cursor === scan.current.cursors[kind])
          )
            throw new Error(
              "작업 조회 페이지를 확인할 수 없습니다. 다시 불러오세요.",
            );
        });
        pages.forEach((page, i) => {
          const kind = kinds[i];
          page.items.forEach((row) =>
            scan.current[kind].set(metadataKey(row), row),
          );
          scan.current.cursors[kind] = page.next_cursor || "";
          scan.current.done[kind] = page.next_cursor === null;
          scan.current.scanned += page.scanned_documents;
        });
        scan.current.ended_at = new Date().toISOString();
        setRows({
          jobs: [...scan.current.jobs.values()],
          runs: [...scan.current.runs.values()],
        });
        setProgress({
          loaded: true,
          scanned: scan.current.scanned,
          complete: scan.current.done.jobs && scan.current.done.runs,
        });
      }
    } catch (e) {
      if (!request.signal.aborted)
        setError(
          e instanceof Error ? e.message : "사용량을 불러오지 못했습니다.",
        );
    } finally {
      if (controller.current === request) setBusy(false);
    }
  }
  const summary = operationsSummary(rows.jobs, rows.runs, month);
  const filtered = summary.runs.filter(
    (row) =>
      filter === "all" ||
      (filter === "errors"
        ? row.error_code || row.status === "FAILED" || row.status === "PARTIAL"
        : ["RUNNING", "QUEUED"].includes(row.status)),
  );
  function download() {
    const content = {
      month,
      timezone: "UTC",
      scope: "stored_metadata_creation_month",
      pagination_exhausted: progress.complete,
      atomic_snapshot: false,
      started_at: scan.current.started_at,
      ended_at: scan.current.ended_at,
      dashboard: dashboard?.month === month ? dashboard : null,
      jobs: summary.jobs,
      runs: summary.runs,
      unknown_creation_date: summary.unknown_creation_date,
    };
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(content, null, 2)], {
        type: "application/json",
      }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `sciencetalk-operations-${month}.json`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <details className="settings-card operations-panel">
      <summary>작업·사용량</summary>
      <label className="field">
        집계 월 (UTC)
        <input
          type="month"
          value={month}
          min="2000-01"
          max="2100-12"
          disabled={busy}
          onChange={(e) => {
            setMonth(e.target.value);
            setDashboard(null);
            setShown(20);
          }}
        />
      </label>
      <div className="coverage-actions">
        <button
          className="button secondary"
          disabled={busy || !/^\d{4}-\d{2}$/.test(month)}
          onClick={() => void collect(true)}
        >
          사용량·작업 불러오기
        </button>
        {progress.loaded && !progress.complete && (
          <button
            className="button secondary"
            disabled={busy}
            onClick={() => void collect(false)}
          >
            남은 페이지 계속 집계
          </button>
        )}
        {busy && (
          <button
            className="button secondary"
            onClick={() => {
              controller.current?.abort();
              setBusy(false);
            }}
          >
            사용량 조회 중단
          </button>
        )}
        {progress.loaded && (
          <button
            className="button secondary"
            disabled={busy}
            onClick={download}
          >
            사용량 JSON
          </button>
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {progress.loaded && (
        <>
          <p role="status">
            {progress.complete ? "모든 페이지 조회" : "일부 페이지 조회"} ·
            메타데이터 {progress.scanned}문서 · 생성월 기준 업로드{" "}
            {summary.jobs.length}개 / 실행 {summary.runs.length}개
          </p>
          <p className="muted">
            페이지를 읽는 동안 상태가 바뀔 수 있습니다. 실행 호출 수는 선택한
            월에 생성된 실행의 현재 누적 시도 수입니다. 월별 전송 예약량은 아래
            로컬 원장을 따릅니다.
          </p>
          {(summary.unknown_creation_date > 0 ||
            summary.unknown_sizes > 0 ||
            summary.unknown_durations > 0 ||
            summary.unknown_modes > 0 ||
            summary.metadata_issues > 0) && (
            <p>
              집계 미상: 생성일 {summary.unknown_creation_date} · 파일 크기{" "}
              {summary.unknown_sizes} · 음성 길이 {summary.unknown_durations} ·
              실행 모드 {summary.unknown_modes} · 형식 확인 필요 문서{" "}
              {summary.metadata_issues}
            </p>
          )}
          <div className="term-table-wrap">
            <table className="term-table">
              <caption>사용자별 생성월 사용량 · 확인된 값의 합계</caption>
              <thead>
                <tr>
                  <th>사용자 UID</th>
                  <th>업로드</th>
                  <th>실제 / 모의 실행</th>
                  <th>누적 전송 시도</th>
                  <th>파일 MiB</th>
                  <th>음성 분</th>
                </tr>
              </thead>
              <tbody>
                {summary.owners.map((row) => (
                  <tr key={row.uid}>
                    <td>
                      {userNames.get(row.uid) || row.uid}
                      {userNames.has(row.uid) && <small>{row.uid}</small>}
                    </td>
                    <td>{row.jobs}</td>
                    <td>
                      {row.live_runs} / {row.mock_runs}
                    </td>
                    <td>
                      {row.calls}
                      {row.unknown_calls
                        ? ` (미상 ${row.unknown_calls}건)`
                        : ""}
                    </td>
                    <td>{(row.bytes / 1048576).toFixed(2)}</td>
                    <td>
                      {(row.seconds / 60).toFixed(2)}
                      {row.unknown_duration
                        ? ` (미상 ${row.unknown_duration}건)`
                        : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            업로드 상태:{" "}
            {Object.entries(summary.jobStatuses)
              .map(([key, count]) => `${labels[key] || "미확인"} ${count}`)
              .join(" · ") || "없음"}
          </p>
          <p>
            실행 상태:{" "}
            {Object.entries(summary.runStatuses)
              .map(([key, count]) => `${labels[key] || "미확인"} ${count}`)
              .join(" · ") || "없음"}
          </p>
          <details>
            <summary>업로드 작업 목록</summary>
            <ul>
              {summary.jobs.slice(0, shown).map((row) => (
                <li key={metadataKey(row)}>
                  {labels[row.status] || "미확인"} · 프로젝트{" "}
                  {short(row.project_id)} / 작업 {short(row.job_id)} · 사용자{" "}
                  {row.owner_uid || "미상"} · {row.created_at || "생성일 미상"}
                </li>
              ))}
            </ul>
            {summary.jobs.length > shown && (
              <button
                className="button secondary"
                onClick={() => setShown((n) => n + 20)}
              >
                업로드 더 보기
              </button>
            )}
          </details>
          <label className="field">
            실행 표시
            <select
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setShown(20);
              }}
            >
              <option value="all">전체 실행</option>
              <option value="active">대기·진행 중</option>
              <option value="errors">실패·일부 완료·오류</option>
            </select>
          </label>
          <ul>
            {filtered.slice(0, shown).map((row) => (
              <li key={metadataKey(row)}>
                <strong>
                  {row.mode === "live"
                    ? "실제"
                    : row.mode === "mock"
                      ? "모의"
                      : "미확인"}{" "}
                  · {labels[row.status] || "미확인"}
                </strong>{" "}
                · 프로젝트 {short(row.project_id)} / 작업 {short(row.job_id)} /
                실행 {short(row.run_id || "")} ·{" "}
                {row.created_at || "생성일 미상"}
                {row.error_code ? ` · ${row.error_code}` : ""}
                <details>
                  <summary>실행 상태 자세히</summary>
                  <p>
                    사용자 {row.owner_uid || "미상"} · 현재 누적 시도{" "}
                    {row.external_asr_calls ?? "미상"}회 · 제공자 청구액 미확인
                  </p>
                  <ul>
                    {Object.entries(row.providers || {}).map(([key, value]) => (
                      <li key={key}>
                        {key}: {labels[value.status] || value.status} · 조각{" "}
                        {value.completed_chunks ?? "?"}/
                        {value.total_chunks ?? "?"}
                      </li>
                    ))}
                  </ul>
                </details>
              </li>
            ))}
          </ul>
          {filtered.length > shown && (
            <button
              className="button secondary"
              onClick={() => setShown((n) => n + 20)}
            >
              실행 더 보기
            </button>
          )}
        </>
      )}
      {dashboard?.month === month && (
        <section aria-label="로컬 전송 원장">
          <h3>로컬 전송 원장</h3>
          <p className="muted">조회 {dashboard.observed_at}</p>
          <p>
            {month} (UTC) 예약 {dashboard.local_reservations.month_calls}회 /{" "}
            {dashboard.local_reservations.month_seconds}초 · 오늘 예약{" "}
            {dashboard.local_reservations.day_calls ?? "해당 월 아님"}회
          </p>
          {dashboard.local_reservations.day_calls !== null && (
            <p>
              현재 설정 기준 로컬 잔여: 오늘{" "}
              {Math.max(
                0,
                dashboard.policy.effective.daily_calls -
                  dashboard.local_reservations.day_calls,
              )}
              회 · 이번 달{" "}
              {Math.max(
                0,
                dashboard.policy.effective.monthly_calls -
                  dashboard.local_reservations.month_calls,
              )}
              회 /{" "}
              {Math.max(
                0,
                dashboard.policy.effective.monthly_seconds -
                  dashboard.local_reservations.month_seconds,
              )}
              초
            </p>
          )}
          <p>
            월 목표 {dashboard.policy.policy.monthly_budget_krw}원 · 실제 청구액
            / 남은 원화 예산 미확인
          </p>
          <p>
            Cloudflare{" "}
            {dashboard.connections.cloudflare === "configured"
              ? "키 설정됨 · 실제 연결/요금제 미확인"
              : "비활성"}{" "}
            · Google STT는 신규 2개 AI 실행에 사용 · OpenRouter 신규 실행 비활성화
          </p>
          <details>
            <summary>원장·무료 한도 기준</summary>
            <p>
              원장은 이 서버·인증 프로젝트·설정 계정의 전송 의도입니다. 제공자
              접수·청구 확정이 아니며 실패·미확정 요청을 차감 복구하지 않습니다.
              다른 앱/PC의 사용량과 Firestore 실제 할당량은 포함하지 않습니다.
              기존 사용자 미상 예약{" "}
              {dashboard.local_reservations.legacy_unattributed_calls}회는
              사용자 한도에 보수적으로 포함합니다.
            </p>
            <p>
              공식 안내 확인 {dashboard.reference.checked_at}: Workers Free 일일{" "}
              {dashboard.reference.cloudflare.free_neurons_per_day.toLocaleString()}{" "}
              Neurons (UTC), Firestore 적격 무료 DB 읽기{" "}
              {dashboard.reference.firestore.free_reads_per_day.toLocaleString()}{" "}
              / 쓰기{" "}
              {dashboard.reference.firestore.free_writes_per_day.toLocaleString()}
              회/일 (미국 태평양 시간). 실제 잔여량은 미확인입니다.
            </p>
            <p>
              <a
                href={dashboard.reference.cloudflare.source}
                target="_blank"
                rel="noreferrer"
              >
                Cloudflare 기준
              </a>{" "}
              ·{" "}
              <a
                href={dashboard.reference.firestore.source}
                target="_blank"
                rel="noreferrer"
              >
                Firestore 기준
              </a>
            </p>
          </details>
        </section>
      )}
      <PolicyControls disabled={busy} onSaved={() => setDashboard(null)} />
    </details>
  );
}
