import { useEffect, useState, type FormEvent } from "react";
import {
  Activity,
  AudioLines,
  BookOpen,
  Check,
  ChevronRight,
  CircleHelp,
  FlaskConical,
  FolderClosed,
  FolderOpen,
  LayoutDashboard,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { api } from "./services/api";
import type { Project, System, Transcript } from "./types";
import TranscriptEditor from "./components/TranscriptEditor";
import Modal from "./components/Modal";

type Page = "projects" | "review" | "system" | "guide";
export default function App() {
  const [page, setPage] = useState<Page>("projects");
  const [projects, setProjects] = useState<Project[]>([]);
  const [system, setSystem] = useState<System | null>(null);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [query, setQuery] = useState("");
  const [connected, setConnected] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [modal, setModal] = useState(false);
  const [detail, setDetail] = useState<Project | null>(null);
  const [creating, setCreating] = useState(false);
  async function load() {
    setLoading(true);
    setError("");
    try {
      await api.health();
      setConnected(true);
      const [p, s, t] = await Promise.all([
        api.projects(),
        api.system(),
        api.transcript(),
      ]);
      setProjects(p.items);
      setSystem(s);
      setTranscript(t);
    } catch {
      setConnected(false);
      setError(
        "로컬 API에 연결할 수 없습니다. FastAPI 서버가 8000 포트에서 실행 중인지 확인하세요.",
      );
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setCreating(true);
    try {
      const p = await api.createProject(
        String(data.get("title")),
        String(data.get("description")),
      );
      setProjects((previous) => [p, ...previous]);
      setModal(false);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "프로젝트 생성 실패");
    } finally {
      setCreating(false);
    }
  }
  const filtered = projects.filter((p) =>
    `${p.title} ${p.description}`.toLowerCase().includes(query.toLowerCase()),
  );
  const reviewed =
    transcript?.segments.filter((s) => s.status === "REVIEWED").length || 0;
  const nav = [
    { id: "projects", label: "연구 프로젝트", icon: LayoutDashboard },
    { id: "review", label: "샘플 전사 검토", icon: AudioLines },
    { id: "system", label: "연결 및 환경", icon: Settings2 },
  ] as const;
  return (
    <div className="app-shell">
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
            <AudioLines size={24} strokeWidth={2} />
          </span>
          <span>
            ScienceTalk<small>STUDIO</small>
          </span>
        </a>
        <div className="workspace-label">RESEARCH WORKSPACE</div>
        <nav aria-label="주 메뉴">
          {nav.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${page === item.id ? "active" : ""}`}
              onClick={() => setPage(item.id)}
            >
              <item.icon size={19} />
              {item.label}
              {item.id === "review" && <span className="nav-count">6</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-note">
          <ShieldCheck size={21} />
          <strong>
            발화는 그대로,
            <br />
            검토는 더 정교하게.
          </strong>
          <p>
            학생의 과학적 오류도
            <br />
            소중한 연구 자료입니다.
          </p>
        </div>
        <div className="sidebar-bottom">
          <button
            className={`nav-item ${page === "guide" ? "active" : ""}`}
            onClick={() => setPage("guide")}
          >
            <CircleHelp size={19} />
            이용 안내
          </button>
          <div className="profile">
            <span className="profile-avatar">연</span>
            <div>
              <strong>로컬 연구자</strong>
              <small>Mock 세션 · Google 로그인 미연결</small>
            </div>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div>
            <span className="breadcrumb">내 작업 공간</span>
            <ChevronRight size={14} />
            <strong>
              {page === "projects"
                ? "연구 프로젝트"
                : page === "review"
                  ? "전사 검토실"
                  : page === "system"
                    ? "연결 및 환경"
                    : "이용 안내"}
            </strong>
          </div>
          <div className="topbar-status">
            <span className={`connection-dot ${connected ? "online" : ""}`} />
            {connected
              ? "로컬 API 연결됨"
              : loading
                ? "API 연결 확인 중"
                : "API 연결 안 됨"}
            <span className="mode-badge">MOCK MODE</span>
          </div>
        </header>
        <main id="main">
          <div className="mock-banner">
            <FlaskConical size={17} />
            <span>
              <strong>안전한 로컬 체험 모드</strong> · 합성 데이터로 작업 흐름을
              확인합니다. 실제 음성 전송과 API 비용은 발생하지 않습니다.
            </span>
          </div>
          {error && (
            <div className="error" role="alert">
              {error} <button onClick={() => void load()}>다시 연결</button>
            </div>
          )}
          {page === "projects" && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">YOUR RESEARCH, IN FOCUS</div>
                  <h1>연구 프로젝트</h1>
                  <p>교실의 작은 대화에서, 과학적 사고의 흐름을 발견하세요.</p>
                </div>
                <button
                  className="button primary"
                  disabled={!connected}
                  onClick={() => setModal(true)}
                >
                  <Plus size={18} />새 프로젝트
                </button>
              </div>
              <section className="welcome-card">
                <div className="welcome-copy">
                  <span className="feature-label">
                    <Sparkles size={15} />
                    SCIENCETALK WORKFLOW
                  </span>
                  <h2>
                    전사에 쏟던 시간,
                    <br />
                    <span>담화를 이해하는 시간으로.</span>
                  </h2>
                  <p>
                    세 AI의 전사 후보를 비교하고, 차이가 있는 구간을 검토하세요.
                    <br />
                    마지막 판단은 언제나 연구자의 몫입니다.
                  </p>
                  <button
                    className="button hero-button"
                    disabled={!transcript}
                    onClick={() => setPage("review")}
                  >
                    <AudioLines size={18} />
                    샘플 전사문 검토하기
                  </button>
                  <small>합성 전사문 6개 · 외부 API 연결 없이 체험</small>
                </div>
                <div className="workflow-art" aria-hidden="true">
                  <div className="art-caption">
                    ONE CONVERSATION. THREE PERSPECTIVES.
                  </div>
                  <div className="wave-bars">
                    {Array.from({ length: 43 }, (_, i) => (
                      <i
                        key={i}
                        style={{
                          height: `${12 + Math.abs(Math.sin(i * 1.4) * Math.cos(i * 0.45)) * 64}px`,
                        }}
                      />
                    ))}
                  </div>
                  <div className="model-chips">
                    <span>Whisper</span>
                    <span>Google STT</span>
                    <span>Qwen ASR</span>
                  </div>
                  <div className="art-connector" />
                  <div className="consensus-chip">
                    <Check size={15} />
                    비교 · 검토 · 연구자 확인
                  </div>
                  <span className="art-mock">
                    워크플로 개념도 · 실제 분석 결과 아님
                  </span>
                </div>
              </section>
              <section className="stats-grid" aria-label="작업 현황">
                <div className="stat-card">
                  <span className="stat-icon mint">
                    <FolderClosed size={20} />
                  </span>
                  <div>
                    <span>내 프로젝트</span>
                    <strong>
                      {loading ? "—" : projects.length}
                      <small>개</small>
                    </strong>
                  </div>
                  <span className="stat-note">로컬에 저장</span>
                </div>
                <div className="stat-card">
                  <span className="stat-icon lavender">
                    <AudioLines size={20} />
                  </span>
                  <div>
                    <span>체험 가능한 발화</span>
                    <strong>
                      {transcript ? 6 : "—"}
                      <small>개</small>
                    </strong>
                  </div>
                  <span className="stat-note">합성 샘플</span>
                </div>
                <div className="stat-card">
                  <span className="stat-icon peach">
                    <ShieldCheck size={20} />
                  </span>
                  <div>
                    <span>샘플 연구자 확인</span>
                    <strong>
                      {reviewed}
                      <small>/ 6 구간</small>
                    </strong>
                  </div>
                  <span className="stat-note">AI 합의와 별도</span>
                </div>
              </section>
              <section className="projects-section">
                <div className="section-heading">
                  <div>
                    <h2>
                      나의 연구 공간 <span>{projects.length}</span>
                    </h2>
                    <p>프로젝트별로 연구 주제와 메모를 정리하세요.</p>
                  </div>
                  <label className="search-box">
                    <Search size={17} />
                    <input
                      aria-label="프로젝트 검색"
                      placeholder="프로젝트 검색"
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
                {filtered.length ? (
                  <div className="project-grid">
                    {filtered.map((p) => (
                      <button
                        className="project-card"
                        key={p.id}
                        onClick={() => setDetail(p)}
                      >
                        <div className="project-card-top">
                          <span className="project-icon">
                            <FolderOpen size={23} />
                          </span>
                          <span className="tag">로컬 Mock</span>
                        </div>
                        <h3>{p.title}</h3>
                        <p>
                          {p.description || "연구 메모를 추가하지 않았습니다."}
                        </p>
                        <div className="project-card-footer">
                          <span>
                            {new Date(p.created_at).toLocaleDateString("ko-KR")}
                          </span>
                          <span>
                            프로젝트 보기 <ChevronRight size={14} />
                          </span>
                        </div>
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="empty-projects">
                    <span className="empty-icon">
                      <FolderOpen size={29} />
                    </span>
                    <h3>
                      {query
                        ? "검색 결과가 없습니다"
                        : "첫 연구 공간을 만들어 보세요"}
                    </h3>
                    <p>
                      {query
                        ? "다른 제목이나 연구 메모로 검색해 보세요."
                        : "프로젝트를 만들고 연구 주제와 메모를 로컬에 저장할 수 있습니다."}
                    </p>
                    {!query && (
                      <button
                        className="button secondary"
                        disabled={!connected}
                        onClick={() => setModal(true)}
                      >
                        <Plus size={16} />
                        프로젝트 만들기
                      </button>
                    )}
                  </div>
                )}
              </section>
              <div className="principle-strip">
                <BookOpen size={21} />
                <div>
                  <strong>학생의 생각을 고치지 않습니다.</strong>
                  <span>
                    과학 용어는 전사 오류의 검토를 돕는 단서입니다. 학생의
                    개념을 정답에 맞춰 바꾸지 않습니다.
                  </span>
                </div>
                <span className="principle-label">OUR RESEARCH PRINCIPLE</span>
              </div>
            </>
          )}
          {page === "review" &&
            (transcript ? (
              <TranscriptEditor
                transcript={transcript}
                setTranscript={setTranscript}
                onClose={() => setPage("projects")}
              />
            ) : (
              <div className="empty-projects">
                로컬 API 연결 후 샘플을 불러올 수 있습니다.
              </div>
            ))}
          {page === "system" && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">CONNECTIONS & ENVIRONMENT</div>
                  <h1>연결 및 환경</h1>
                  <p>현재 연결 상태를 정확하게 확인하세요.</p>
                </div>
                <button
                  className="button secondary"
                  onClick={() => void load()}
                >
                  <Activity size={17} />
                  상태 새로고침
                </button>
              </div>
              <section className="settings-card">
                <h2>로컬 개발 환경</h2>
                <p>
                  FastAPI와 브라우저가 통신합니다. 프로젝트와 샘플 수정본은 개발
                  PC에 저장됩니다.
                </p>
                <div className="service-row">
                  <span>FastAPI</span>
                  <span className={`tag ${connected ? "green" : "amber"}`}>
                    {connected ? "연결됨" : "연결 안 됨"}
                  </span>
                </div>
                {system?.services.map((s) => (
                  <div className="service-row" key={s.name}>
                    <span>{s.name}</span>
                    <span className="tag">미연결</span>
                  </div>
                ))}
              </section>
              <section className="settings-card">
                <h2>외부 전송 및 예산</h2>
                <p>
                  실제 녹음 업로드와 외부 ASR 호출은 비활성화되어 있습니다. 현재
                  버전은 Mock 모드만 지원합니다.
                </p>
                <div className="service-row">
                  <span>Mock ASR 비용</span>
                  <strong>0원</strong>
                </div>
                <div className="service-row">
                  <span>개발 목표 월 예산</span>
                  <strong>{system?.monthly_budget_krw ?? "—"}원</strong>
                </div>
                <p className="muted small">
                  목표 예산은 클라우드 청구 상한이 아닙니다. 실제 비용
                  예약·정산과 운영 인증은 후속 단계입니다.
                </p>
              </section>
            </>
          )}
          {page === "guide" && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">GETTING STARTED</div>
                  <h1>작은 대화에서 시작하는 연구</h1>
                  <p>현재 사용할 수 있는 기능과 다음 단계를 안내합니다.</p>
                </div>
              </div>
              <section className="settings-card guide">
                <h2>지금 확인할 수 있어요</h2>
                <ol>
                  <li>
                    연구 프로젝트에서 제목과 메모를 입력해 새 프로젝트를
                    만드세요.
                  </li>
                  <li>
                    샘플 전사 검토에서 발화를 선택하고 세 Mock 후보를
                    비교하세요.
                  </li>
                  <li>
                    전사문과 화자를 수정한 후 저장하거나 연구자 확인을
                    완료하세요.
                  </li>
                  <li>
                    TXT·CSV·JSON으로 내려받으세요. JSON에는 원본 후보와 수정
                    이력이 포함됩니다.
                  </li>
                </ol>
                <h2>이후 연결할 기능</h2>
                <p>
                  Google 로그인과 사용자 승인, Firestore, 실제 녹음 업로드,
                  Cloud Tasks, 세 외부 ASR API, 원본 음성 재생은 아직 연결되지
                  않았습니다.
                </p>
                <h2>연구 자료를 안전하게</h2>
                <p>
                  이 버전에는 실제 학생 녹음을 입력하지 마세요. 브라우저 초안과
                  서버 수정본은 개발용이며 자동 삭제 정책이 아직 적용되지
                  않았습니다.
                </p>
              </section>
            </>
          )}
          <footer className="page-footer">
            <span>ScienceTalk Studio</span>
            <span>과학 교실 담화 연구를 위한 전사·검토 작업 공간</span>
            <span>Phase 1 · v0.1.0</span>
          </footer>
        </main>
      </div>
      {modal && (
        <Modal onClose={() => setModal(false)}>
          <section
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="new-project-heading"
            onKeyDown={(e) => {
              if (e.key === "Escape") setModal(false);
            }}
          >
            <div className="modal-heading">
              <h2 id="new-project-heading">새 연구 프로젝트</h2>
              <button
                className="icon-button"
                aria-label="닫기"
                onClick={() => setModal(false)}
              >
                <X size={20} />
              </button>
            </div>
            <p className="muted">
              연구 주제를 정리하는 로컬 Mock 프로젝트입니다.
            </p>
            <form onSubmit={(e) => void create(e)}>
              <label className="field">
                프로젝트 제목
                <input
                  autoFocus
                  name="title"
                  required
                  maxLength={100}
                  pattern=".*\S.*"
                  placeholder="예: 힘과 운동에 대한 소집단 담화"
                />
              </label>
              <label className="field">
                연구 메모 <span className="muted">선택</span>
                <textarea
                  name="description"
                  maxLength={1000}
                  rows={4}
                  placeholder="연구 목적이나 분석하고 싶은 장면을 적어 보세요."
                />
              </label>
              <p className="small muted">
                학생의 실명 등 개인정보는 입력하지 마세요.
              </p>
              <div className="modal-actions">
                <button
                  className="button secondary"
                  type="button"
                  onClick={() => setModal(false)}
                >
                  취소
                </button>
                <button
                  className="button primary"
                  disabled={creating}
                  type="submit"
                >
                  {creating ? "만드는 중…" : "프로젝트 만들기"}
                </button>
              </div>
            </form>
          </section>
        </Modal>
      )}
      {detail && (
        <Modal onClose={() => setDetail(null)}>
          <section
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="detail-heading"
          >
            <div className="modal-heading">
              <h2 id="detail-heading">{detail.title}</h2>
              <button
                className="icon-button"
                autoFocus
                aria-label="닫기"
                onClick={() => setDetail(null)}
              >
                <X size={20} />
              </button>
            </div>
            <p className="project-description">
              {detail.description || "연구 메모가 없습니다."}
            </p>
            <div className="editor-notice">
              현재는 프로젝트 제목·메모 저장까지 지원합니다. 녹음 업로드와 전사
              작업은 후속 단계에서 연결됩니다.
            </div>
            <button
              className="button primary"
              onClick={() => {
                setDetail(null);
                setPage("review");
              }}
            >
              공통 샘플로 검토 체험
            </button>
          </section>
        </Modal>
      )}
    </div>
  );
}
