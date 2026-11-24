import { useEffect, useState, type FormEvent } from "react";
import { Archive, ArchiveRestore, X } from "lucide-react";
import Modal from "../../components/Modal";
import { api } from "../../services/api";
import type { Member, Project } from "../../types";

export default function ProjectDialog({
  project,
  uid,
  onClose,
  onSaved,
}: {
  project: Project | null;
  uid: string;
  onClose: () => void;
  onSaved: (p: Project) => void;
}) {
  const [title, setTitle] = useState(project?.title || "");
  const [description, setDescription] = useState(project?.description || "");
  const [members, setMembers] = useState<Member[]>([]);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const owner = !project || project.owner_uid === uid;
  useEffect(() => {
    let active = true;
    if (project)
      void api
        .members(project)
        .then((r) => {
          if (active) setMembers(r.items);
        })
        .catch(() => {
          if (active) setError("공유 정보를 불러오지 못했습니다.");
        });
    return () => {
      active = false;
    };
  }, [project?.id, project?.revision]);
  async function run(action: () => Promise<Project>) {
    setBusy(true);
    setError("");
    setSaved("");
    try {
      const next = await action();
      onSaved(next);
      setSaved("저장됨");
    } catch (e) {
      setError(e instanceof Error ? e.message : "저장 실패");
    } finally {
      setBusy(false);
    }
  }
  function save(event: FormEvent) {
    event.preventDefault();
    void run(() =>
      project
        ? api.updateProject(project, title, description)
        : api.createProject(title, description),
    );
  }
  return (
    <Modal onClose={onClose}>
      <section
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="project-heading"
      >
        <div className="modal-heading">
          <h2 id="project-heading">{project ? "프로젝트" : "새 프로젝트"}</h2>
          <button className="icon-button" aria-label="닫기" onClick={onClose}>
            <X size={20} />
          </button>
        </div>
        <form onSubmit={save}>
          <label className="field">
            제목
            <input
              autoFocus
              name="title"
              required
              maxLength={100}
              value={title}
              disabled={!owner || busy}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label className="field">
            메모
            <textarea
              name="description"
              rows={4}
              maxLength={1000}
              value={description}
              disabled={!owner || busy}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {saved && (
            <p className="save-message" role="status">
              {saved}
            </p>
          )}
          <div className="modal-actions">
            {project && owner && (
              <button
                className="button text-button"
                type="button"
                disabled={busy}
                onClick={() =>
                  void run(() =>
                    project.archived
                      ? api.restoreProject(project)
                      : api.archiveProject(project),
                  )
                }
              >
                {project.archived ? (
                  <ArchiveRestore size={16} />
                ) : (
                  <Archive size={16} />
                )}{" "}
                {project.archived ? "복원" : "보관"}
              </button>
            )}
            <button
              className="button secondary"
              type="button"
              onClick={onClose}
            >
              닫기
            </button>
            {owner && (
              <button
                className="button primary"
                disabled={busy || !title.trim()}
                type="submit"
              >
                {busy ? "저장 중…" : project ? "저장" : "만들기"}
              </button>
            )}
          </div>
        </form>
        {project && (
          <section className="sharing">
            <h3>공유</h3>
            <div className="member-list">
              {members.map((member) => (
                <div className="member-row" key={member.uid}>
                  <div>
                    <strong>{member.display_name}</strong>
                    <small>{member.email}</small>
                  </div>
                  {member.uid === project.owner_uid ? (
                    <span className="tag">소유자</span>
                  ) : owner ? (
                    <button
                      className="button export"
                      disabled={busy}
                      onClick={() =>
                        void run(() => api.removeMember(project, member.uid))
                      }
                    >
                      해제
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
            {owner && !project.archived && (
              <form
                className="invite-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  void run(async () => {
                    const next = await api.invite(project, email);
                    setEmail("");
                    return next;
                  });
                }}
              >
                <label className="sr-only" htmlFor="invite-email">
                  공유할 사용자 이메일
                </label>
                <input
                  id="invite-email"
                  type="email"
                  required
                  value={email}
                  placeholder="승인된 사용자 이메일"
                  maxLength={254}
                  onChange={(e) => setEmail(e.target.value)}
                />
                <button className="button secondary" disabled={busy}>
                  추가
                </button>
              </form>
            )}
          </section>
        )}
      </section>
    </Modal>
  );
}
