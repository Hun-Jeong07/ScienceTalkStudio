import { useState } from "react";
import { api } from "../../services/api";
import type { AudioJob } from "../../types";
import type {
  DeletionRequest,
  RetentionCategory,
  RetentionPreview,
  RetentionState,
} from "../../types/retention";
import {
  deletionStatus,
  retentionLabels,
  retentionCategories,
} from "../../types/retention";
import RetentionImpact from "../../components/RetentionImpact";
import RetentionHistory from "../../components/RetentionHistory";
import { useRetentionTask } from "../retention/useRetentionTask";
const reasons = {
  research_complete: "연구 종료",
  mistaken_upload: "잘못 올린 자료",
  consent_withdrawn: "동의 철회",
  other: "기타",
};
export default function RetentionPanel({ job }: { job: AudioJob }) {
  const task = useRetentionTask();
  const [state, setState] = useState<RetentionState | null>(null);
  const [categories, setCategories] = useState<RetentionCategory[]>([]),
    [impact, setImpact] = useState<RetentionPreview | null>(null);
  const [reason, setReason] =
      useState<DeletionRequest["reason"]>("research_complete"),
    [reference, setReference] = useState("");
  const [holdReason, setHoldReason] = useState(""),
    [withdrawReason, setWithdrawReason] = useState("");
  function check<T extends { project_id: string; job_id: string }>(
    value: T,
  ): T {
    if (value.project_id !== job.project_id || value.job_id !== job.id)
      throw new Error("다른 작업의 응답입니다.");
    return value;
  }
  function load() {
    void task.run(
      (signal) =>
        api.retentionState(job, signal).then((value) => {
          check(value);
          value.items.forEach(check);
          if (value.execution_available !== false)
            throw new Error("보존 상태 형식이 다릅니다.");
          return value;
        }),
      (data) => {
        setState(data);
        setImpact(null);
      },
    );
  }
  function update(row: DeletionRequest) {
    check(row);
    setState((prev) =>
      prev
        ? {
            ...prev,
            items: [row, ...prev.items.filter((item) => item.id !== row.id)],
          }
        : null,
    );
    setImpact(null);
  }
  function hold() {
    if (!state || !holdReason.trim()) return;
    const data = {
      expected_revision: state.hold.revision,
      reason: holdReason.trim(),
      active: !state.hold.active,
    };
    void task.run(
      () =>
        api.saveRetentionHold(job, {
          ...data,
          request_id: task.id({ kind: "hold", ...data }),
        }),
      (value) => {
        setState((prev) => (prev ? { ...prev, hold: value } : null));
        setHoldReason("");
        setImpact(null);
      },
      true,
    );
  }
  function preview() {
    if (!categories.length) return;
    void task.run(
      (signal) =>
        api.retentionPreview(job, categories, signal).then((value) => {
          check(value);
          if (
            JSON.stringify([...value.categories].sort()) !==
              JSON.stringify([...categories].sort()) ||
            value.execution_available !== false
          )
            throw new Error("미리보기 범위가 다릅니다.");
          return value;
        }),
      setImpact,
    );
  }
  function create() {
    if (!impact) return;
    const data = { categories: [...categories].sort(), reason, reference };
    void task.run(
      () =>
        api.createDeletionRequest(job, {
          ...data,
          preview_token: impact.preview_token,
          request_id: task.id({ kind: "create", ...data }),
        }),
      (value) => {
        update(value);
        setCategories([]);
        setReference("");
      },
      true,
    );
  }
  return (
    <details
      className="settings-card retention-panel"
      onToggle={(e) => {
        if (e.target === e.currentTarget && !e.currentTarget.open)
          task.cancelRead();
      }}
    >
      <summary>보존·삭제 요청</summary>
      <button
        type="button"
        className="button secondary"
        disabled={task.busy}
        onClick={load}
      >
        보존 상태 불러오기
      </button>
      {task.error && (
        <p role="alert" className="error">
          {task.error}
        </p>
      )}
      {state && (
        <>
          <p>실제 삭제 실행은 아직 연결되지 않았습니다.</p>
          <ul>
            {retentionCategories.map((kind) => (
              <li key={kind}>
                {retentionLabels[kind]} ·{" "}
                {state.policy.policy.days[kind] === null
                  ? "기간 미설정"
                  : `${state.policy.policy.days[kind]}일`}
              </li>
            ))}
          </ul>
          {state.policy.policy.authority && (
            <p>기간 근거 · {state.policy.policy.authority}</p>
          )}
          <details>
            <summary>보존 보호 · {state.hold.active ? "켜짐" : "꺼짐"}</summary>
            {state.hold.reason && <p>{state.hold.reason}</p>}
            <label className="field">
              보호 변경 이유
              <input
                value={holdReason}
                maxLength={300}
                disabled={task.busy}
                onChange={(e) => setHoldReason(e.target.value)}
              />
            </label>
            <button
              type="button"
              className="button secondary"
              disabled={task.busy || !holdReason.trim()}
              onClick={hold}
            >
              {state.hold.active ? "보존 보호 해제" : "보존 보호 켜기"}
            </button>
            <RetentionHistory
              key={`hold:${state.hold.revision}`}
              title="보존 보호 이력"
              load={(cursor) => api.retentionHoldHistory(job, cursor)}
            />
          </details>
          <fieldset disabled={task.busy}>
            <legend>삭제를 요청할 자료</legend>
            {retentionCategories.map((kind) => (
              <label key={kind}>
                <input
                  type="checkbox"
                  checked={categories.includes(kind)}
                  onChange={(e) => {
                    setImpact(null);
                    setCategories((prev) =>
                      e.target.checked
                        ? [...prev, kind]
                        : prev.filter((value) => value !== kind),
                    );
                  }}
                />
                {retentionLabels[kind]}
              </label>
            ))}
          </fieldset>
          <button
            type="button"
            className="button secondary"
            disabled={task.busy || !categories.length}
            onClick={preview}
          >
            선택 자료 영향 확인
          </button>
          {impact && (
            <>
              <RetentionImpact preview={impact} />
              <label className="field">
                요청 이유
                <select
                  value={reason}
                  disabled={task.busy}
                  onChange={(e) => setReason(e.target.value as typeof reason)}
                >
                  {Object.entries(reasons).map(([key, label]) => (
                    <option value={key} key={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                근거·참조 번호 (선택)
                <input
                  value={reference}
                  maxLength={200}
                  disabled={task.busy}
                  onChange={(e) => setReference(e.target.value)}
                />
              </label>
              <button
                type="button"
                className="button primary"
                disabled={task.busy}
                onClick={create}
              >
                삭제 요청 접수
              </button>
            </>
          )}
          <details>
            <summary>삭제 요청 {state.items.length}개</summary>
            <label className="field">
              철회 이유
              <input
                value={withdrawReason}
                maxLength={300}
                disabled={task.busy}
                onChange={(e) => setWithdrawReason(e.target.value)}
              />
            </label>
            {state.items.map((row) => (
              <article key={row.id}>
                <strong>{deletionStatus[row.status]}</strong>
                <p>
                  {row.categories
                    .map((kind) => retentionLabels[kind])
                    .join(" · ")}
                </p>
                <small>
                  {new Date(row.created_at).toLocaleString("ko-KR")}
                </small>
                {row.decision_reason && <p>{row.decision_reason}</p>}
                {["REQUESTED", "APPROVED"].includes(row.status) && (
                  <button
                    type="button"
                    className="button secondary"
                    disabled={task.busy || !withdrawReason.trim()}
                    onClick={() => {
                      const data = {
                        action: "withdraw" as const,
                        expected_revision: row.revision,
                        reason: withdrawReason.trim(),
                      };
                      void task.run(
                        () =>
                          api.withdrawDeletionRequest(row, {
                            ...data,
                            request_id: task.id({
                              kind: "withdraw",
                              id: row.id,
                              ...data,
                            }),
                          }),
                        (value) => {
                          update(value);
                          setWithdrawReason("");
                        },
                        true,
                      );
                    }}
                  >
                    이 요청 철회
                  </button>
                )}
                <RetentionHistory
                  key={`${row.id}:${row.revision}`}
                  title="요청 이력"
                  load={() => api.deletionHistory(row)}
                />
              </article>
            ))}
            {state.next_cursor && (
              <button
                type="button"
                className="button secondary"
                disabled={task.busy}
                onClick={() =>
                  void task.run(
                    (signal) =>
                      api.deletionRequests(job, state.next_cursor!, signal),
                    (data) =>
                      setState((prev) =>
                        prev
                          ? {
                              ...prev,
                              items: [
                                ...prev.items,
                                ...data.items.filter(
                                  (row) =>
                                    !prev.items.some(
                                      (old) => old.id === row.id,
                                    ),
                                ),
                              ],
                              next_cursor: data.next_cursor,
                            }
                          : null,
                      ),
                  )
                }
              >
                요청 더 보기
              </button>
            )}
          </details>
        </>
      )}
    </details>
  );
}
