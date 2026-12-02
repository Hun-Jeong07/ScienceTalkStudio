import { useState } from "react";
import type { RetentionAudit } from "../types/retention";
import { useRetentionTask } from "../features/retention/useRetentionTask";
const actions: Record<string, string> = {
  request: "요청",
  approve: "승인",
  reject: "거절",
  withdraw: "철회",
};
export default function RetentionHistory({
  title,
  load,
}: {
  title: string;
  load: (
    cursor?: string,
  ) => Promise<{
    items: RetentionAudit[];
    next_cursor?: string | null;
    truncated?: boolean;
  }>;
}) {
  const task = useRetentionTask();
  const [items, setItems] = useState<RetentionAudit[]>([]),
    [next, setNext] = useState<string | null>(null),
    [truncated, setTruncated] = useState(false);
  function fetch(cursor = "") {
    void task.run(
      () => load(cursor),
      (data) => {
        setItems((prev) => (cursor ? [...prev, ...data.items] : data.items));
        setNext(data.next_cursor || null);
        setTruncated(!!data.truncated);
      },
    );
  }
  return (
    <details
      onToggle={(e) => {
        if (!e.currentTarget.open) task.cancelRead();
      }}
    >
      <summary>{title}</summary>
      <button
        type="button"
        className="button secondary"
        disabled={task.busy}
        onClick={() => fetch()}
      >
        이력 불러오기
      </button>
      {task.error && (
        <p role="alert" className="error">
          {task.error}
        </p>
      )}
      <ul>
        {items.map((item, i) => (
          <li key={`${item.request_id || i}:${i}`}>
            {new Date(item.created_at).toLocaleString("ko-KR")} ·{" "}
            {actions[item.action || ""] || "설정 변경"} · {item.reason || ""}
            <small> · 기록자 {item.actor_uid}</small>
          </li>
        ))}
      </ul>
      {next && (
        <button
          type="button"
          className="button secondary"
          disabled={task.busy}
          onClick={() => fetch(next)}
        >
          이력 더 보기
        </button>
      )}
      {truncated && <p className="muted">최근 50개 이력입니다.</p>}
    </details>
  );
}
