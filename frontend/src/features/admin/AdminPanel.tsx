import { useEffect, useState } from "react";
import { api } from "../../services/api";
import type { AppUser } from "../../types";
import ScienceTermsAdmin from "./ScienceTermsAdmin";
import OperationsPanel from "./OperationsPanel";
import RetentionAdmin from "./RetentionAdmin";
import AccessAuditPanel from "../../components/AccessAuditPanel";
const labels = {
  pending: "승인 대기",
  researcher: "연구자",
  collaborator: "협업자",
  admin: "관리자",
};
export default function AdminPanel() {
  const [users, setUsers] = useState<AppUser[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function load(offset = 0) {
    setError("");
    setBusy(true);
    try {
      const result = await api.users(offset);
      setUsers((previous) =>
        offset ? [...previous, ...result.items] : result.items,
      );
      setNext(result.next_offset);
    } catch (e) {
      setError(e instanceof Error ? e.message : "조회 실패");
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function update(
    user: AppUser,
    role: "researcher" | "collaborator" | "pending",
  ) {
    setBusy(true);
    setError("");
    try {
      const updated = await api.approve(user.uid, role);
      setUsers((previous) =>
        previous.map((u) => (u.uid === updated.uid ? updated : u)),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "변경 실패");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="page-heading">
        <h1>사용자 승인</h1>
        <button
          className="button secondary"
          disabled={busy}
          onClick={() => void load()}
        >
          새로고침
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <ScienceTermsAdmin />
      <OperationsPanel users={users} />
      <RetentionAdmin />
      <AccessAuditPanel scope="admin" />
      <section className="settings-card user-list">
        {users.map((user) => (
          <div className="user-row" key={user.uid}>
            <div>
              <strong>{user.display_name}</strong>
              <small>{user.email}</small>
            </div>
            {user.role === "admin" ? (
              <span className="tag">관리자</span>
            ) : (
              <label>
                <span className="sr-only">{user.display_name} 권한</span>
                <select
                  aria-label={`${user.display_name} 권한`}
                  value={user.role}
                  disabled={busy}
                  onChange={(event) =>
                    void update(
                      user,
                      event.target.value as
                        | "researcher"
                        | "collaborator"
                        | "pending",
                    )
                  }
                >
                  {(["pending", "researcher", "collaborator"] as const).map(
                    (role) => (
                      <option key={role} value={role}>
                        {labels[role]}
                      </option>
                    ),
                  )}
                </select>
              </label>
            )}
          </div>
        ))}
        {!users.length && !busy && (
          <p className="muted">등록된 사용자가 없습니다.</p>
        )}
        {next !== null && (
          <button
            className="button secondary"
            disabled={busy}
            onClick={() => void load(next)}
          >
            더 보기
          </button>
        )}
      </section>
    </>
  );
}
