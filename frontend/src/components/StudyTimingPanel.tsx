import { useEffect, useRef, useState } from "react";
import type { ReviewContext } from "../types";
import type {
  StudyCondition,
  TimingAction,
  TimingActive,
  TimingHistory,
  TimingPage,
  TimingSession,
} from "../types/study-timing";
import { api } from "../services/api";
import { timingCSV, timingJSON } from "../services/study-timing-export";
import { useRetentionTask } from "../features/retention/useRetentionTask";
const labels: Record<StudyCondition, string> = {
  cloudflare: "Cloudflare 단독",
  google: "Google 단독",
  openrouter: "Qwen 단독",
  consensus: "다중 ASR 합의",
  assisted_review: "ScienceTalk 검토",
};
const states = {
  RUNNING: "측정 중",
  PAUSED: "일시정지",
  COMPLETED: "종료",
  EXCLUDED: "분석 제외",
};
const duration = (ms: number) =>
  [
    Math.floor(ms / 3600000),
    Math.floor(ms / 60000) % 60,
    Math.floor(ms / 1000) % 60,
  ]
    .map((v) => v.toString().padStart(2, "0"))
    .join(":");
const actions = {
  start: "시작",
  heartbeat: "시간 확인",
  pause: "일시정지",
  resume: "재개",
  finish: "종료",
  exclude: "측정 제외",
  include: "측정 복원",
};
const same = (row: ReviewContext, context: ReviewContext) =>
  row.project_id === context.project_id &&
  row.job_id === context.job_id &&
  row.run_id === context.run_id;

export default function StudyTimingPanel({
  context,
}: {
  context: ReviewContext;
}) {
  const task = useRetentionTask();
  const [page, setPage] = useState<TimingPage | null>(null),
    [condition, setCondition] = useState<StudyCondition>("assisted_review");
  const [armed, setArmed] = useState(false),
    [visible, setVisible] = useState(!document.hidden),
    [reason, setReason] = useState("");
  const [history, setHistory] = useState<{
    id: string;
    data: TimingHistory;
  } | null>(null);
  const [download, setDownload] = useState<{
      url: string;
      name: string;
    } | null>(null),
    downloadUrl = useRef<string | null>(null);
  const beat = useRef<() => void>(() => {});
  const active = page?.own_active || null;
  const current = active && same(active, context) ? active : null;
  useEffect(() => {
    const changed = () => {
      setVisible(!document.hidden);
      if (document.hidden) setArmed(false);
    };
    document.addEventListener("visibilitychange", changed);
    return () => {
      document.removeEventListener("visibilitychange", changed);
      if (downloadUrl.current) URL.revokeObjectURL(downloadUrl.current);
    };
  }, []);
  useEffect(() => {
    if (task.error) setArmed(false);
  }, [task.error]);
  useEffect(() => {
    if (
      !armed ||
      !visible ||
      !current ||
      current.state !== "RUNNING" ||
      task.busy ||
      task.error
    )
      return;
    const id = window.setInterval(() => beat.current(), 30000);
    return () => window.clearInterval(id);
  }, [armed, visible, current?.id, current?.state, task.busy, task.error]);
  function update(row: TimingSession) {
    setPage((old) =>
      old
        ? {
            ...old,
            items: same(row, context)
              ? [row, ...old.items.filter((s) => s.id !== row.id)]
              : old.items,
            own_active:
              row.state === "RUNNING"
                ? row
                : old.own_active?.id === row.id
                  ? null
                  : old.own_active,
          }
        : old,
    );
  }
  function change(row: TimingActive, action: TimingAction) {
    const input = {
      expected_revision: row.revision,
      action,
      reason: action === "exclude" || action === "include" ? reason : "",
    };
    void task.run(
      () =>
        api.changeTiming(context, row.id, {
          ...input,
          request_id: task.id({ id: row.id, ...input }),
        }),
      (result) => {
        update(result);
        if (result.id === active?.id || result.state === "RUNNING")
          setArmed(result.state === "RUNNING");
      },
      true,
    );
  }
  beat.current = () => {
    if (current) change(current, "heartbeat");
  };
  function load(more = false) {
    setArmed(false);
    void task.run(
      async (signal): Promise<TimingPage> => {
        try {
          return await api.studyTimings(
            context,
            more ? page?.next_cursor || "" : "",
            signal,
          );
        } catch (error) {
          if (signal.aborted) throw error;
          const own = await api.ownTiming(signal);
          if (!own.active) throw error;
          return {
            items: [],
            next_cursor: null,
            can_measure: false,
            can_manage: false,
            available_conditions: [],
            own_active: own.active,
            heartbeat_seconds: 30,
            maximum_gap_seconds: 90,
            access_limited: true,
          };
        }
      },
      (next) => {
        setPage((old) =>
          more && old && !next.access_limited
            ? {
                ...next,
                items: [
                  ...old.items,
                  ...next.items.filter(
                    (s) => !old.items.some((p) => p.id === s.id),
                  ),
                ],
              }
            : next,
        );
      },
    );
  }
  function start() {
    void task.run(
      () =>
        api.startTiming(context, {
          condition,
          request_id: task.id({ context, condition }),
        }),
      (row) => {
        update(row);
        setArmed(row.state === "RUNNING");
      },
      true,
    );
  }
  function pauseOwn(row: TimingActive) {
    const input = {
      project_id: row.project_id,
      job_id: row.job_id,
      run_id: row.run_id,
      session_id: row.id,
      expected_revision: row.revision,
    };
    void task.run(
      () => api.pauseOwnTiming({ ...input, request_id: task.id(input) }),
      (result) => {
        setPage((old) =>
          old
            ? {
                ...old,
                own_active:
                  old.own_active?.id === result.id ? null : old.own_active,
                items: old.items.map((s) =>
                  s.id === result.id ? { ...s, ...result } : s,
                ),
              }
            : old,
        );
        setArmed(false);
      },
      true,
    );
  }
  function exportRecords(format: "json" | "csv") {
    if (!page) return;
    const text =
      format === "json"
        ? timingJSON(context, page.items, !!page.next_cursor)
        : timingCSV(page.items, !!page.next_cursor);
    const url = URL.createObjectURL(
      new Blob([text], {
        type: format === "json" ? "application/json" : "text/csv;charset=utf-8",
      }),
    );
    if (downloadUrl.current) URL.revokeObjectURL(downloadUrl.current);
    downloadUrl.current = url;
    const name = `sciencetalk-study-timing-${context.run_id}.${format}`;
    setDownload({ url, name });
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
  return (
    <details
      className="study-timing-panel"
      onToggle={(e) => {
        if (!e.currentTarget.open) task.cancelRead();
      }}
    >
      <summary>검토 시간 기록{current ? " · 측정 진행 중" : ""}</summary>
      <p className="muted">
        직접 시작한 측정만 저장합니다. 정확도나 시간 절감 효과를 자동 판정하지
        않습니다.
      </p>
      <button
        className="button secondary"
        disabled={task.busy}
        onClick={() => load()}
      >
        측정 기록 불러오기
      </button>
      {task.error && (
        <p role="alert" className="error">
          {task.error}
        </p>
      )}
      {task.busy && <p role="status">측정 기록 처리 중…</p>}
      {page?.access_limited && (
        <p role="status">
          이 녹음의 기록은 조회할 수 없습니다. 진행 중인 내 측정만 멈출 수
          있습니다.
        </p>
      )}
      {active && !same(active, context) && (
        <div>
          <p>다른 녹음에서 진행 중인 측정이 있습니다.</p>
          <button
            className="button secondary"
            disabled={task.busy}
            onClick={() => pauseOwn(active)}
          >
            진행 중 측정 일시정지
          </button>
        </div>
      )}
      {current && (
        <section aria-label="현재 시간 측정">
          <p>
            <strong>
              {labels[current.condition]} · {duration(current.active_ms)}
            </strong>{" "}
            저장됨
          </p>
          {current.needs_confirmation && (
            <p>
              연결 확인이 늦었습니다. 긴 공백은 저장 시간에 포함하지 않습니다.
            </p>
          )}
          <div className="button-row">
            {!armed && (
              <button
                className="button secondary"
                disabled={task.busy || !page?.can_manage}
                onClick={() => change(current, "heartbeat")}
              >
                측정 상태 확인·이어가기
              </button>
            )}
            <button
              className="button secondary"
              disabled={task.busy}
              onClick={() =>
                page?.can_manage ? change(current, "pause") : pauseOwn(current)
              }
            >
              측정 일시정지
            </button>
            <button
              className="button secondary"
              disabled={task.busy || !page?.can_manage}
              onClick={() => change(current, "finish")}
            >
              측정 종료
            </button>
          </div>
          <p className="muted">
            30초마다 시간을 확인해 저장합니다. 90초를 넘긴 확인 공백은
            제외합니다.
          </p>
        </section>
      )}
      {page?.can_measure && (
        <div className="study-timing-controls">
          <label>
            측정 조건
            <select
              value={condition}
              disabled={task.busy || !!active}
              onChange={(e) => setCondition(e.target.value as StudyCondition)}
            >
              {Object.entries(labels).map(([key, label]) => (
                <option
                  key={key}
                  value={key}
                  disabled={
                    !page.available_conditions.includes(key as StudyCondition)
                  }
                >
                  {label}
                </option>
              ))}
            </select>
          </label>
          <button
            className="button"
            disabled={
              task.busy ||
              !!active ||
              !page.available_conditions.includes(condition)
            }
            onClick={start}
          >
            시간 측정 시작
          </button>
        </div>
      )}
      {page && !page.access_limited && page.items.length === 0 && (
        <p>저장된 측정이 없습니다.</p>
      )}
      {page && (
        <>
          <div className="button-row">
            <button
              className="button secondary"
              disabled={task.busy || !page.items.length}
              onClick={() => exportRecords("json")}
            >
              측정 JSON
            </button>
            <button
              className="button secondary"
              disabled={task.busy || !page.items.length}
              onClick={() => exportRecords("csv")}
            >
              측정 CSV
            </button>
          </div>
          {page.next_cursor && (
            <p className="muted">
              내보내기는 화면에 불러온 기록 기준입니다. 더 불러올 기록이
              있습니다.
            </p>
          )}
          {download && (
            <a href={download.url} download={download.name}>
              측정 파일 다시 열기
            </a>
          )}
          {page.can_manage && (
            <label>
              측정 제외·복원 이유
              <input
                maxLength={160}
                value={reason}
                disabled={task.busy}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
          )}
          <ul className="study-timing-list">
            {page.items.map((row) => (
              <li key={row.id}>
                <strong>
                  {labels[row.condition]} · {states[row.state]} ·{" "}
                  {duration(row.active_ms)}
                </strong>
                <span>
                  {" "}
                  {new Date(row.started_at).toLocaleString()} · {row.owner_name}{" "}
                  · {row.reference.mode === "mock" ? "모의 자료" : "실제 모드"}{" "}
                  · 공백 제외 {duration(row.excluded_gap_ms)}
                </span>
                <div className="button-row">
                  {page.can_measure && row.state === "PAUSED" && (
                    <button
                      className="button secondary"
                      disabled={task.busy || !!active}
                      onClick={() => change(row, "resume")}
                    >
                      이 측정 재개
                    </button>
                  )}
                  {page.can_manage && row.state === "PAUSED" && (
                    <button
                      className="button secondary"
                      disabled={task.busy}
                      onClick={() => change(row, "finish")}
                    >
                      이 측정 종료
                    </button>
                  )}
                  {page.can_manage && (
                    <button
                      className="button secondary"
                      disabled={task.busy || !reason.trim()}
                      onClick={() =>
                        change(
                          row,
                          row.state === "EXCLUDED" ? "include" : "exclude",
                        )
                      }
                    >
                      {row.state === "EXCLUDED"
                        ? "측정 포함 복원"
                        : "측정에서 제외"}
                    </button>
                  )}
                  <button
                    className="button secondary"
                    disabled={task.busy}
                    onClick={() =>
                      void task.run(
                        (signal) =>
                          api.timingHistory(context, row.id, "", signal),
                        (data) => setHistory({ id: row.id, data }),
                      )
                    }
                  >
                    측정 이력
                  </button>
                </div>
              </li>
            ))}
          </ul>
          {page.next_cursor && (
            <button
              className="button secondary"
              disabled={task.busy}
              onClick={() => load(true)}
            >
              측정 기록 더 보기
            </button>
          )}
        </>
      )}
      {history && (
        <section aria-label="시간 측정 이력">
          <ol>
            {history.data.items.map((event) => (
              <li key={event.id}>
                {actions[event.action]} ·{" "}
                {new Date(event.created_at).toLocaleString()} · +
                {event.credited_ms / 1000}초 {event.reason}
              </li>
            ))}
          </ol>
          {history.data.next_cursor && (
            <button
              className="button secondary"
              disabled={task.busy}
              onClick={() =>
                void task.run(
                  (signal) =>
                    api.timingHistory(
                      context,
                      history.id,
                      history.data.next_cursor!,
                      signal,
                    ),
                  (data) =>
                    setHistory({
                      id: history.id,
                      data: {
                        ...data,
                        items: [...history.data.items, ...data.items],
                      },
                    }),
                )
              }
            >
              측정 이력 더 보기
            </button>
          )}
        </section>
      )}
    </details>
  );
}
