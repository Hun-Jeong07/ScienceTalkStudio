import { useEffect, useState } from "react";
import {
  AudioLines,
  CircleHelp,
  FolderOpen,
  LayoutDashboard,
  LogOut,
  Plus,
  Search,
  Settings2,
  Users,
  X,
  Upload,
} from "lucide-react";
import { api } from "./services/api";
import { AuthProvider, useAuth } from "./features/auth/AuthProvider";
import ProjectDialog from "./features/projects/ProjectDialog";
import AdminPanel from "./features/admin/AdminPanel";
import type { Project, ReviewContext, System, Transcript } from "./types";
import TranscriptEditor from "./components/TranscriptEditor";
import UploadJobs from "./features/uploads/UploadJobs";
import RunReview from "./features/uploads/RunReview";
import WorkDashboard from "./features/projects/WorkDashboard";
import AccessAuditPanel from "./components/AccessAuditPanel";

type Page = "projects" | "uploads" | "review" | "system" | "guide" | "admin";
const roles = {
  admin: "관리자",
  researcher: "연구자",
  collaborator: "협업자",
  pending: "승인 대기",
};
function Workspace() {
  const auth = useAuth();
  const [page, setPage] = useState<Page>(() =>
    window.location.hash.startsWith("#uploads")
      ? "uploads"
      : window.location.hash.startsWith("#review?")
        ? "review"
        : "projects",
  );
  const [reviewContext, setReviewContext] = useState<ReviewContext | null>(
    () => {
      if (!window.location.hash.startsWith("#review?")) return null;
      const params = new URLSearchParams(window.location.hash.split("?")[1]);
      const project_id = params.get("project"),
        job_id = params.get("job"),
        run_id = params.get("run");
      return project_id && job_id && run_id
        ? { project_id, job_id, run_id }
        : null;
    },
  );
  function openReview(context: ReviewContext) {
    setReviewContext(context);
    window.history.replaceState(
      null,
      "",
      `#review?${new URLSearchParams({ project: context.project_id, job: context.job_id, run: context.run_id })}`,
    );
    setPage("review");
  }
  async function closeReview() {
    if (reviewContext) {
      if (
        !projects.some((project) => project.id === reviewContext.project_id)
      ) {
        try {
          const target = await api.project(reviewContext.project_id);
          setProjects((previous) => [
            target,
            ...previous.filter((project) => project.id !== target.id),
          ]);
        } catch (e) {
          setError(
            e instanceof Error ? e.message : "원래 작업을 열 수 없습니다.",
          );
          return;
        }
      }
      window.history.replaceState(
        null,
        "",
        `#uploads?${new URLSearchParams({ project: reviewContext.project_id, job: reviewContext.job_id, run: reviewContext.run_id })}`,
      );
      setPage("uploads");
    } else setPage("projects");
  }
  const [projects, setProjects] = useState<Project[]>([]);
  const [total, setTotal] = useState(0);
  const [archived, setArchived] = useState(false);
  const [system, setSystem] = useState<System | null>(null);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [modal, setModal] = useState(false);
  const [detail, setDetail] = useState<Project | null>(null);
  const user = auth.user!;
  const approved = user.approved && user.role !== "pending";
  async function load() {
    setLoading(true);
    setError("");
    try {
      const [p, s, t] = await Promise.all([
        api.projects(archived),
        api.system(),
        reviewContext ? Promise.resolve(null) : api.transcript(),
      ]);
      setProjects(p.items);
      setTotal(p.total);
      setSystem(s);
      if (t) setTranscript(t);
    } catch (e) {
      setError(e instanceof Error ? e.message : "불러오지 못했습니다.");
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    if (approved) void load();
  }, [approved, archived]);
  const nav: { id: Page; label: string; icon: typeof AudioLines }[] = [
    { id: "projects", label: "프로젝트", icon: LayoutDashboard },
    { id: "uploads", label: "음성·작업", icon: Upload },
    { id: "review", label: "전사 검토", icon: AudioLines },
    { id: "system", label: "연결 상태", icon: Settings2 },
  ];
  useEffect(() => {
    if (page !== "uploads" && window.location.hash.startsWith("#uploads"))
      window.history.replaceState(null, "", "#");
    if (
      page !== "review" &&
      page !== "uploads" &&
      window.location.hash.startsWith("#review?")
    )
      window.history.replaceState(null, "", "#");
  }, [page]);
  if (user.role === "admin")
    nav.push({ id: "admin", label: "사용자 승인", icon: Users });
  const filtered = projects.filter((p) =>
    `${p.title} ${p.description}`
      .toLocaleLowerCase()
      .includes(query.toLocaleLowerCase()),
  );
  function saved(project: Project) {
    if (!detail || detail.archived !== project.archived) {
      setModal(false);
      setDetail(null);
      void load();
      return;
    }
    setDetail(project);
    setProjects((previous) =>
      previous.map((p) => (p.id === project.id ? project : p)),
    );
  }
  return (
    <div className="app-shell compact-ui">
      <a className="skip-link" href="#main">
        본문으로 이동
      </a>
      <aside className="sidebar">
        <a
          className="brand"
          href="#"
          onClick={(e) => {
            e.preventDefault();
            setPage("projects");
          }}
        >
          <span className="brand-symbol">
            <AudioLines size={24} />
          </span>
          <span>
            ScienceTalk<small>STUDIO</small>
          </span>
        </a>
        {approved && (
          <nav aria-label="주 메뉴">
            {nav.map((item) => (
              <button
                key={item.id}
                className={`nav-item ${page === item.id ? "active" : ""}`}
                onClick={() => setPage(item.id)}
              >
                <item.icon size={19} />
                {item.label}
              </button>
            ))}
          </nav>
        )}
        <div className="sidebar-bottom">
          {approved && (
            <button
              className={`nav-item ${page === "guide" ? "active" : ""}`}
              onClick={() => setPage("guide")}
            >
              <CircleHelp size={19} />
              도움말
            </button>
          )}
          <div className="profile">
            <span className="profile-avatar">
              {user.display_name.slice(0, 1)}
            </span>
            <div>
              <strong>{user.display_name}</strong>
              {user.display_name !== roles[user.role] && (
                <small>{roles[user.role]}</small>
              )}
            </div>
            <button
              className="icon-button signout"
              aria-label="로그아웃"
              onClick={() => void auth.logout()}
            >
              <LogOut size={17} />
            </button>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <strong>
            {!approved
              ? "승인 대기"
              : page === "projects"
                ? "프로젝트"
                : page === "uploads"
                  ? "음성·작업"
                  : page === "review"
                    ? "전사 검토"
                    : page === "system"
                      ? "연결 상태"
                      : page === "admin"
                        ? "사용자 승인"
                        : "도움말"}
          </strong>
          <div className="topbar-status">
            {auth.mode !== "firebase" && (
              <span className="mode-badge">
                {auth.mode === "mock" ? "체험 모드" : "로컬 인증"}
              </span>
            )}
          </div>
        </header>
        <main id="main">
          {!approved ? (
            <section className="account-state">
              <Users size={30} />
              <h1>승인 대기</h1>
              <p>관리자 승인 후 이용할 수 있습니다.</p>
              <p className="muted">{user.email}</p>
              <button
                className="button primary"
                disabled={auth.loading}
                onClick={() => void auth.refresh()}
              >
                승인 상태 확인
              </button>
              {auth.mode === "mock" && <MockAccountSelect />}
            </section>
          ) : (
            <>
              {error && (
                <div className="error" role="alert">
                  {error}
                  <button onClick={() => void load()}>다시 시도</button>
                </div>
              )}
              {page === "projects" && (
                <>
                  <div className="page-heading">
                    <h1>프로젝트</h1>
                    {user.role !== "collaborator" && (
                      <button
                        className="button primary"
                        onClick={() => {
                          setDetail(null);
                          setModal(true);
                        }}
                      >
                        <Plus size={18} />새 프로젝트
                      </button>
                    )}
                  </div>
                  <div className="project-controls">
                    <div className="project-tabs">
                      <button
                        className={!archived ? "active" : ""}
                        onClick={() => setArchived(false)}
                      >
                        전체 {archived ? "" : total}
                      </button>
                      <button
                        className={archived ? "active" : ""}
                        onClick={() => setArchived(true)}
                      >
                        보관함
                      </button>
                    </div>
                    <label className="search-box">
                      <Search size={17} />
                      <input
                        aria-label="프로젝트 검색"
                        placeholder="검색"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                      />
                      {query && (
                        <button
                          aria-label="검색 초기화"
                          onClick={() => setQuery("")}
                        >
                          <X size={14} />
                        </button>
                      )}
                    </label>
                  </div>
                  {loading ? (
                    <p className="muted loading-line" role="status">
                      불러오는 중…
                    </p>
                  ) : filtered.length ? (
                    <div className="project-grid">
                      {filtered.map((p) => (
                        <button
                          className="project-card"
                          key={p.id}
                          onClick={() => {
                            setDetail(p);
                            setModal(true);
                          }}
                        >
                          <div className="project-card-top">
                            <span className="project-icon">
                              <FolderOpen size={23} />
                            </span>
                            {p.owner_uid !== user.uid && (
                              <span className="tag">공유받음</span>
                            )}
                          </div>
                          <h3>{p.title}</h3>
                          {p.description && <p>{p.description}</p>}
                          <div className="project-card-footer">
                            <span>
                              {new Date(p.created_at).toLocaleDateString(
                                "ko-KR",
                              )}
                            </span>
                            {p.collaborator_uids.length > 0 && (
                              <span>공유 {p.collaborator_uids.length}명</span>
                            )}
                          </div>
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div className="empty-projects">
                      <FolderOpen size={30} />
                      <p>
                        {query
                          ? "검색 결과가 없습니다."
                          : archived
                            ? "보관된 프로젝트가 없습니다."
                            : "프로젝트가 없습니다."}
                      </p>
                    </div>
                  )}
                  {projects.length < total && (
                    <button
                      className="button secondary load-more"
                      onClick={() =>
                        void api
                          .projects(archived, projects.length)
                          .then((p) =>
                            setProjects((previous) => [
                              ...previous,
                              ...p.items,
                            ]),
                          )
                          .catch((e) => setError(e.message))
                      }
                    >
                      더 보기
                    </button>
                  )}
                  <WorkDashboard
                    key={`${user.uid}-${archived}`}
                    archived={archived}
                    onOpenReview={openReview}
                    onOpenJobs={(project, job, run) => {
                      void api
                        .project(project)
                        .then((target) => {
                          if (target.archived !== archived)
                            throw new Error(
                              "프로젝트 보관 상태가 바뀌었습니다. 목록을 새로고침하세요.",
                            );
                          setProjects((previous) => [
                            target,
                            ...previous.filter((p) => p.id !== target.id),
                          ]);
                          window.history.replaceState(
                            null,
                            "",
                            `#uploads?${new URLSearchParams({ project, job, ...(run ? { run } : {}) })}`,
                          );
                          setPage("uploads");
                        })
                        .catch((e) =>
                          setError(
                            e instanceof Error
                              ? e.message
                              : "작업을 열 수 없습니다.",
                          ),
                        );
                    }}
                  />
                  <section className="sample-shortcut">
                    <span className="stat-icon mint">
                      <AudioLines size={21} />
                    </span>
                    <div>
                      <strong>샘플 전사문</strong>
                      <span>
                        합성 발화 {transcript?.segments.length || 0}개
                      </span>
                    </div>
                    <button
                      className="button secondary"
                      disabled={loading}
                      onClick={() => {
                        setReviewContext(null);
                        window.history.replaceState(null, "", "#");
                        if (transcript) setPage("review");
                        else
                          void api
                            .transcript()
                            .then((data) => {
                              setTranscript(data);
                              setPage("review");
                            })
                            .catch((e) => setError(e.message));
                      }}
                    >
                      검토하기
                    </button>
                  </section>
                </>
              )}
              {page === "uploads" && (
                <UploadJobs
                  projects={projects}
                  uid={user.uid}
                  cloudflareEnabled={
                    system?.external_calls_enabled === true &&
                    system.mode === "cloudflare"
                  }
                  onOpenReview={openReview}
                />
              )}
              {page === "review" && reviewContext && (
                <RunReview
                  key={`${auth.mode}-${user.uid}-${reviewContext.run_id}`}
                  context={reviewContext}
                  uid={user.uid}
                  authMode={auth.mode}
                  onClose={closeReview}
                />
              )}
              {page === "review" &&
                !reviewContext &&
                window.location.hash.startsWith("#review?") && (
                  <p role="alert" className="error">
                    전사 링크를 확인하세요.
                  </p>
                )}
              {page === "review" &&
                !reviewContext &&
                !window.location.hash.startsWith("#review?") &&
                transcript && (
                  <TranscriptEditor
                    key={`${auth.mode}-${user.uid}`}
                    draftScope={`${auth.mode}-${user.uid}`}
                    transcript={transcript}
                    setTranscript={setTranscript}
                    onClose={() => setPage("projects")}
                  />
                )}
              {page === "system" && (
                <>
                  <div className="page-heading">
                    <h1>연결 상태</h1>
                    <button
                      className="button secondary"
                      onClick={() => void load()}
                    >
                      새로고침
                    </button>
                  </div>
                  <AccessAuditPanel key={`${user.uid}-mine`} />
                  <section className="settings-card">
                    <div className="service-row">
                      <span>API 서버</span>
                      <span className="tag green">연결됨</span>
                    </div>
                    {system?.services.map((service) => (
                      <div className="service-row" key={service.name}>
                        <span>{service.name}</span>
                        <span
                          className={`tag ${service.status === "connected" ? "green" : ""}`}
                        >
                          {{
                            connected: "연결됨",
                            configured: "설정됨",
                            mock: "체험",
                            emulator: "로컬",
                            not_connected: "미연결",
                          }[service.status] || "미연결"}
                        </span>
                      </div>
                    ))}
                  </section>
                  {auth.mode === "mock" && (
                    <section className="settings-card">
                      <h2>테스트 계정</h2>
                      <MockAccountSelect />
                    </section>
                  )}
                </>
              )}
              {page === "admin" && user.role === "admin" && <AdminPanel />}
              {page === "guide" && (
                <>
                  <div className="page-heading">
                    <h1>도움말</h1>
                  </div>
                  <section className="settings-card guide">
                    <ol>
                      <li>프로젝트를 만들고 메모를 정리합니다.</li>
                      <li>샘플 전사문에서 후보를 비교하고 수정합니다.</li>
                      <li>저장 후 TXT·CSV·JSON으로 내려받습니다.</li>
                    </ol>
                    <p>실제 음성 업로드는 준비 중입니다.</p>
                    <details>
                      <summary>전사 원칙</summary>
                      <p>
                        학생의 과학적 오류도 원발화대로 보존합니다. AI 합의는
                        연구자 확인과 구분합니다.
                      </p>
                    </details>
                  </section>
                </>
              )}
            </>
          )}
        </main>
      </div>
      {modal && (
        <ProjectDialog
          key={detail?.id || "new"}
          project={detail}
          uid={user.uid}
          onClose={() => {
            setModal(false);
            setDetail(null);
          }}
          onSaved={saved}
        />
      )}
    </div>
  );
}
function MockAccountSelect() {
  const auth = useAuth();
  return (
    <label className="mock-account">
      <span className="sr-only">테스트 계정</span>
      <select
        aria-label="테스트 계정"
        value={
          sessionStorage.getItem("sciencetalk.mock-user") || "mock-researcher"
        }
        onChange={(event) => auth.switchMock(event.target.value)}
      >
        <option value="mock-researcher">연구자</option>
        <option value="mock-other">다른 연구자</option>
        <option value="mock-pending">신규 연구자</option>
        <option value="mock-admin">관리자</option>
      </select>
    </label>
  );
}
function SessionScreen() {
  const auth = useAuth();
  if (auth.loading && !auth.user)
    return (
      <div className="login-screen">
        <p role="status">로그인 확인 중…</p>
      </div>
    );
  if (auth.user) return <Workspace key={`${auth.mode}-${auth.user.uid}`} />;
  return (
    <main className="login-screen">
      <div className="login-card">
        <span className="brand-symbol">
          <AudioLines size={27} />
        </span>
        <h1>ScienceTalk Studio</h1>
        <p>과학 교실 담화 전사·검토</p>
        {auth.error && (
          <p className="error" role="alert">
            {auth.error}
          </p>
        )}
        <button className="button primary" onClick={() => void auth.login()}>
          {auth.mode === "mock" ? "체험 시작" : "Google로 로그인"}
        </button>
        {auth.mode !== "firebase" && (
          <small>{auth.mode === "mock" ? "체험 모드" : "로컬 인증"}</small>
        )}
      </div>
    </main>
  );
}
export default function App() {
  return (
    <AuthProvider>
      <SessionScreen />
    </AuthProvider>
  );
}
