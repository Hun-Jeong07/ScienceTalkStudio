import { retentionReasons } from "../../types/retention";
import { useState } from "react";
import { api } from "../../services/api";
import type {
  DeletionRequest,
  RetentionCategory,
  RetentionPolicy,
  RetentionPreview,
} from "../../types/retention";
import {
  deletionStatus,
  retentionCategories,
  retentionLabels,
} from "../../types/retention";
import RetentionHistory from "../../components/RetentionHistory";
import RetentionImpact from "../../components/RetentionImpact";
import { useRetentionTask } from "../retention/useRetentionTask";
const key = (row: DeletionRequest) =>
  `${row.project_id}/${row.job_id}/${row.id}`;
export default function RetentionAdmin() {
  const task = useRetentionTask();
  const [policy, setPolicy] = useState<RetentionPolicy | null>(null);
  const [days, setDays] = useState<Record<RetentionCategory, string>>({
    original_audio: "",
    temporary_audio: "",
    asr_original: "",
    reviewed_transcript: "",
    edit_history: "",
  });
  const [authority, setAuthority] = useState(""),
    [policyReason, setPolicyReason] = useState("");
  const [rows, setRows] = useState<DeletionRequest[]>([]),
    [next, setNext] = useState<string | null>(null),
    [loaded, setLoaded] = useState(false);
  const [selected, setSelected] = useState(""),
    [impact, setImpact] = useState<RetentionPreview | null>(null),
    [reason, setReason] = useState("");
  const row = rows.find((value) => key(value) === selected);
  function applyPolicy(value: RetentionPolicy) {
    if (
      value.execution_available !== false ||
      value.policy.automatic_execution !== false
    )
      throw new Error("보존 정책 형식이 다릅니다.");
    setPolicy(value);
    setDays(
      Object.fromEntries(
        retentionCategories.map((kind) => [
          kind,
          value.policy.days[kind] === null
            ? ""
            : String(value.policy.days[kind]),
        ]),
      ) as typeof days,
    );
    setAuthority(value.policy.authority);
    setImpact(null);
  }
  function savePolicy() {
    if (!policy || !policyReason.trim()) return;
    const values = {} as Record<RetentionCategory, number | null>;
    for (const kind of retentionCategories) {
      const value = days[kind].trim();
      if (value && (!/^\d+$/.test(value) || Number(value) > 36500)) {
        task.setError("기간은 빈칸 또는 0~36500 정수 일수로 입력하세요.");
        return;
      }
      values[kind] = value ? Number(value) : null;
    }
    if (Object.values(values).some((v) => v !== null) && !authority.trim()) {
      task.setError("기간을 정한 연구윤리·기관 지침 근거를 입력하세요.");
      return;
    }
    const data = {
      expected_revision: policy.revision,
      reason: policyReason.trim(),
      policy: {
        days: values,
        authority: authority.trim(),
        automatic_execution: false as const,
      },
    };
    void task.run(
      () =>
        api.saveRetentionPolicy({
          ...data,
          request_id: task.id({ kind: "policy", ...data }),
        }),
      (value) => {
        applyPolicy(value);
        setPolicyReason("");
      },
      true,
    );
  }
  function load(cursor = "") {
    void task.run(
      (signal) => api.adminDeletionRequests(cursor, signal),
      (data) => {
        setRows((prev) =>
          cursor
            ? [
                ...prev,
                ...data.items.filter(
                  (item) => !prev.some((old) => key(old) === key(item)),
                ),
              ]
            : data.items,
        );
        setNext(data.next_cursor);
        setLoaded(true);
        setSelected("");
        setImpact(null);
      },
    );
  }
  function preview() {
    if (!row) return;
    void task.run(
      (signal) =>
        api.adminDeletionPreview(row, signal).then((value) => {
          if (
            value.project_id !== row.project_id ||
            value.job_id !== row.job_id ||
            value.request_id !== row.id ||
            value.request_revision !== row.revision ||
            value.execution_available !== false
          )
            throw new Error("요청이 바뀌었습니다. 목록을 다시 불러오세요.");
          return value;
        }),
      setImpact,
    );
  }
  function decide(action: "approve" | "reject") {
    if (
      !row ||
      !reason.trim() ||
      (action === "approve" &&
        (!impact ||
          !impact.complete ||
          impact.active_work ||
          impact.hold.active))
    )
      return;
    const data = {
      action,
      expected_revision: row.revision,
      reason: reason.trim(),
      preview_token: action === "approve" ? impact!.preview_token : null,
    };
    void task.run(
      () =>
        api.decideDeletionRequest(row, {
          ...data,
          request_id: task.id({
            kind: "decision",
            key: key(row),
            action,
            revision: row.revision,
            reason: data.reason,
          }),
        }),
      (value) => {
        if (key(value) !== key(row)) throw new Error("다른 요청의 응답입니다.");
        setRows((prev) =>
          prev.map((old) => (key(old) === key(value) ? value : old)),
        );
        setImpact(null);
        setReason("");
      },
      true,
    );
  }
  return (
    <details
      className="settings-card retention-admin"
      onToggle={(e) => {
        if (e.target === e.currentTarget && !e.currentTarget.open)
          task.cancelRead();
      }}
    >
      <summary>보존 정책·삭제 요청</summary>
      {task.error && (
        <p role="alert" className="error">
          {task.error}
        </p>
      )}
      <details>
        <summary>자료별 보존 기간</summary>
        <button
          type="button"
          className="button secondary"
          disabled={task.busy}
          onClick={() =>
            void task.run((signal) => api.retentionPolicy(signal), applyPolicy)
          }
        >
          보존 정책 불러오기
        </button>
        {policy && (
          <>
            <p>
              정책 버전 {policy.revision} · 빈칸은 미설정, 실제 자동 삭제는
              미연결입니다.
            </p>
            <div className="retention-periods">
              {retentionCategories.map((kind) => (
                <label className="field" key={kind}>
                  {retentionLabels[kind]} (일)
                  <input
                    inputMode="numeric"
                    value={days[kind]}
                    maxLength={5}
                    disabled={task.busy}
                    onChange={(e) =>
                      setDays((prev) => ({ ...prev, [kind]: e.target.value }))
                    }
                  />
                </label>
              ))}
            </div>
            <label className="field">
              기간 근거
              <input
                value={authority}
                maxLength={300}
                disabled={task.busy}
                onChange={(e) => setAuthority(e.target.value)}
              />
            </label>
            <label className="field">
              정책 변경 이유
              <input
                value={policyReason}
                maxLength={300}
                disabled={task.busy}
                onChange={(e) => setPolicyReason(e.target.value)}
              />
            </label>
            <button
              type="button"
              className="button primary"
              disabled={task.busy || !policyReason.trim()}
              onClick={savePolicy}
            >
              보존 정책 저장
            </button>
            <RetentionHistory
              key={policy.revision}
              title="보존 정책 이력"
              load={(cursor) => api.retentionPolicyHistory(cursor)}
            />
          </>
        )}
      </details>
      <button
        type="button"
        className="button secondary"
        disabled={task.busy}
        onClick={() => load()}
      >
        삭제 요청 불러오기
      </button>
      {loaded && !rows.length && <p>삭제 요청이 없습니다.</p>}
      <div className="retention-requests">
        {rows.map((item) => (
          <button
            type="button"
            className="button secondary"
            key={key(item)}
            disabled={task.busy}
            aria-pressed={key(item) === selected}
            onClick={() => {
              setSelected(key(item));
              setImpact(null);
              setReason("");
            }}
          >
            {deletionStatus[item.status]} · 작업 {item.job_id.slice(0, 8)} ·{" "}
            {new Date(item.created_at).toLocaleDateString("ko-KR")}
          </button>
        ))}
      </div>
      {next && (
        <button
          type="button"
          className="button secondary"
          disabled={task.busy}
          onClick={() => load(next)}
        >
          삭제 요청 더 보기
        </button>
      )}
      {row && (
        <section aria-label="삭제 요청 검토">
          <p>
            {row.categories.map((kind) => retentionLabels[kind]).join(" · ")} ·
            요청자 {row.requester_uid}
          </p>
          <p>요청 이유 · {retentionReasons[row.reason]}</p>
          {row.reference && <p>참조 · {row.reference}</p>}
          <p>
            승인은 실제 삭제 완료가 아닙니다. 이 화면은 정책과 요청 이력만
            저장합니다.
          </p>
          <button
            type="button"
            className="button secondary"
            disabled={task.busy}
            onClick={preview}
          >
            요청 영향 확인
          </button>
          {impact && <RetentionImpact preview={impact} />}
          {["REQUESTED", "APPROVED"].includes(row.status) && (
            <>
              <label className="field">
                승인·거절 이유
                <input
                  value={reason}
                  maxLength={300}
                  disabled={task.busy}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              {row.status === "REQUESTED" && (
                <button
                  type="button"
                  className="button primary"
                  disabled={
                    task.busy ||
                    !reason.trim() ||
                    !impact ||
                    !impact.complete ||
                    impact.active_work ||
                    impact.hold.active
                  }
                  onClick={() => decide("approve")}
                >
                  삭제 요청 승인
                </button>
              )}
              <button
                type="button"
                className="button secondary"
                disabled={task.busy || !reason.trim()}
                onClick={() => decide("reject")}
              >
                삭제 요청 거절
              </button>
            </>
          )}
          <RetentionHistory
            key={`${key(row)}:${row.revision}`}
            title="삭제 요청 이력"
            load={() => api.deletionHistory(row, true)}
          />
        </section>
      )}
    </details>
  );
}
