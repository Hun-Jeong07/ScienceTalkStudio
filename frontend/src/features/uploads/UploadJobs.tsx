import { useEffect, useRef, useState } from "react";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { api } from "../../services/api";
import type { AudioJob, Project, ReviewContext } from "../../types";
import SpeechAnalysisPanel from "./SpeechAnalysisPanel";
import TranscriptionPanel from "./TranscriptionPanel";

const labels: Record<AudioJob["status"], string> = {
  UPLOADING: "업로드 대기",
  VALIDATING: "음성 확인 중",
  READY: "업로드 완료",
  FAILED: "검증 실패",
  CANCELLED: "취소됨",
  EXPIRED: "기간 만료",
};
const megabytes = (size: number) =>
  size < 1024 * 1024
    ? `${(size / 1024).toFixed(1)} KB`
    : `${(size / 1024 / 1024).toFixed(1)} MB`;

export async function hashFile(
  file: File,
  signal: AbortSignal,
  progress: (value: number) => void,
) {
  const hash = sha256.create();
  for (let offset = 0; offset < file.size; offset += 4 * 1024 * 1024) {
    signal.throwIfAborted();
    hash.update(
      new Uint8Array(
        await file.slice(offset, offset + 4 * 1024 * 1024).arrayBuffer(),
      ),
    );
    progress(
      Math.min(100, Math.round(((offset + 4 * 1024 * 1024) / file.size) * 100)),
    );
  }
  signal.throwIfAborted();
  return bytesToHex(hash.digest());
}

async function visibleJobs(projectId: string, archived = false) {
  const params = new URLSearchParams(window.location.hash.split("?")[1]);
  const result = archived
    ? await api.jobs(projectId, true)
    : await api.jobs(projectId);
  const targetId =
    params.get("project") === projectId ? params.get("job") : null;
  if (targetId && !result.items.some((job) => job.id === targetId)) {
    const target = await api.uploadJob(projectId, targetId);
    if (!!target.archived === archived) return { items: [target, ...result.items] };
  }
  return result;
}

export default function UploadJobs({
  projects,
  uid,
  cloudflareEnabled = false,
  onOpenReview,
}: {
  projects: Project[];
  uid: string;
  cloudflareEnabled?: boolean;
  onOpenReview?: (context: ReviewContext) => void;
}) {
  const [projectId, setProjectId] = useState(
    () =>
      new URLSearchParams(window.location.hash.split("?")[1]).get("project") ||
      projects[0]?.id ||
      "",
  );
  const [jobs, setJobs] = useState<AudioJob[]>([]);
  const [showArchived, setShowArchived] = useState(false);
  const [limits, setLimits] = useState({
    max_bytes: 100 * 1024 * 1024,
    max_seconds: 7200,
  });
  const [file, setFile] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [participants, setParticipants] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);
  const focusedJob = useRef("");
  const pendingRequest = useRef({
    project: "",
    sha: "",
    id: "",
    participants: "",
  });
  const project = projects.find((p) => p.id === projectId);
  const writable = project?.owner_uid === uid && !project.archived;
  const active = jobs.some((j) => j.status === "VALIDATING");

  useEffect(() => {
    if (loading) return;
    const params = new URLSearchParams(window.location.hash.split("?")[1]);
    const jobId =
      params.get("project") === projectId ? params.get("job") : null;
    const key = `${projectId}:${jobId}`;
    if (
      jobId &&
      focusedJob.current !== key &&
      jobs.some((job) => job.id === jobId)
    ) {
      document
        .getElementById(`job-${jobId}`)
        ?.scrollIntoView?.({ block: "start" });
      focusedJob.current = key;
    }
  }, [projectId, loading, jobs]);

  useEffect(() => {
    if (projects.length && !projects.some((p) => p.id === projectId))
      setProjectId(projects[0]?.id || "");
  }, [projects, projectId]);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (!projectId) {
      setJobs([]);
      return;
    }
    const currentParams = new URLSearchParams(
      window.location.hash.split("?")[1],
    );
    if (currentParams.get("project") !== projectId)
      window.history.replaceState(
        null,
        "",
        `#uploads?project=${encodeURIComponent(projectId)}`,
      );
    let alive = true;
    setLoading(true);
    setJobs([]);
    setError("");
    void Promise.all([
      visibleJobs(projectId, showArchived),
      api.uploadLimits(projectId),
    ])
      .then(([result, nextLimits]) => {
        if (alive) {
          setJobs(result.items);
          setLimits(nextLimits);
        }
      })
      .catch((e) => {
        if (alive) setError(e.message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [projectId, showArchived]);
  useEffect(() => {
    if (!projectId || !active || busy) return;
    let alive = true;
    let attempts = 0;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      if (++attempts > 40) {
        window.clearInterval(timer);
        return;
      }
      void visibleJobs(projectId)
        .then((r) => {
          if (alive) setJobs(r.items);
        })
        .catch((e) => {
          if (alive) setError(e.message);
        });
    }, 3000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [projectId, active, busy]);

  function replace(job: AudioJob) {
    setJobs((previous) => {
      const remaining = previous.filter((item) => item.id !== job.id);
      return !!job.archived === showArchived
        ? [job, ...remaining]
        : remaining;
    });
  }
  async function reload() {
    try {
      setJobs((await visibleJobs(projectId, showArchived)).items);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "작업을 불러오지 못했습니다.");
    }
  }
  async function toggleArchived(job: AudioJob) {
    setBusy(true);
    setError("");
    try {
      const updated = showArchived
        ? await api.restoreUploadJob(job)
        : await api.archiveUploadJob(job);
      replace(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : "목록 상태를 변경하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }
  async function upload(selected: File, resume?: AudioJob) {
    if (!consent || !writable || busy) return;
    const count = participants === "" ? null : Number(participants);
    if (
      !resume &&
      count !== null &&
      (!Number.isInteger(count) || count < 1 || count > 100)
    ) {
      setError("참여 인원은 1~100명의 정수로 입력하세요.");
      return;
    }
    if (
      !/\.(mp3|wav)$/i.test(selected.name) ||
      !selected.size ||
      selected.size > limits.max_bytes
    ) {
      setError(
        `MP3/WAV, ${megabytes(limits.max_bytes)} 이하 파일을 선택하세요.`,
      );
      return;
    }
    const transfer = new AbortController();
    controller.current = transfer;
    setBusy(true);
    setError("");
    try {
      const digest = await hashFile(selected, transfer.signal, (value) =>
        setMessage(`파일 확인 ${value}%`),
      );
      if (
        resume &&
        (resume.sha256 !== digest || resume.size_bytes !== selected.size)
      )
        throw new Error("원래 올리던 파일을 선택하세요.");
      if (
        pendingRequest.current.sha !== digest ||
        pendingRequest.current.project !== projectId ||
        pendingRequest.current.participants !== participants
      )
        pendingRequest.current = {
          project: projectId,
          sha: digest,
          id: crypto.randomUUID(),
          participants,
        };
      let job =
        resume ||
        (await api.createUpload(projectId, {
          request_id: pendingRequest.current.id,
          file_name: selected.name,
          size_bytes: selected.size,
          sha256: digest,
          consent: "authorized_non_student",
          participant_count: count,
        }));
      replace(job);
      if (job.storage === "gcs_private") {
        const session = await api.createUploadSession(job, window.location.origin, transfer.signal);
        let offset = session.uploaded_bytes;
        while (offset < selected.size) {
          if (!session.url) throw new Error("GCS 업로드 세션을 다시 발급받으세요.");
          transfer.signal.throwIfAborted();
          setMessage(`GCS 업로드 ${Math.floor((offset / selected.size) * 100)}%`);
          offset = await api.uploadGcsChunk(
            session.url,
            selected.slice(offset, offset + session.chunk_bytes),
            offset,
            selected.size,
            transfer.signal,
          );
          job = { ...job, uploaded_bytes: offset };
          replace(job);
        }
      } else {
        for (
          let offset = job.uploaded_bytes;
          offset < selected.size;
          offset = job.uploaded_bytes
        ) {
          transfer.signal.throwIfAborted();
          setMessage(`업로드 ${Math.floor((offset / selected.size) * 100)}%`);
          job = await api.uploadChunk(
            job,
            offset,
            selected.slice(offset, offset + job.chunk_bytes),
            transfer.signal,
          );
          replace(job);
        }
      }
      transfer.signal.throwIfAborted();
      replace(await api.completeUpload(job));
      pendingRequest.current = {
        project: "",
        sha: "",
        id: "",
        participants: "",
      };
      setParticipants("");
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      setMessage("전송 완료");
    } catch (e) {
      setError(
        transfer.signal.aborted
          ? "전송을 중단했습니다. 같은 파일로 이어 올릴 수 있습니다."
          : e instanceof Error
            ? e.message
            : "전송 실패. 같은 파일로 이어 올리세요.",
      );
      // 모호한 네트워크 실패도 서버에 남은 작업과 실제 전송 위치를 복원한다.
      try {
        setJobs((await visibleJobs(projectId)).items);
      } catch {
        /* 기존 작업 표시 유지 */
      }
    } finally {
      setBusy(false);
      controller.current = null;
    }
  }
  return (
    <section className="uploads-page">
      <div className="page-heading">
        <h1>음성·작업</h1>
        <div className="upload-page-actions">
          <button
            className="button secondary"
            disabled={!projectId || busy}
            onClick={() => setShowArchived((value) => !value)}
          >
            {showArchived ? "일반 작업 보기" : "보관한 작업 보기"}
          </button>
          <button
            className="button secondary"
            disabled={!projectId || busy}
            onClick={() => void reload()}
          >
            새로고침
          </button>
        </div>
      </div>
      {writable && (
        <p className="muted">
          목록에서 숨겨도 원본 음성과 전사 기록은 보존되며 보관한 작업 보기에서 복원할 수 있습니다.
        </p>
      )}
      <label className="field upload-project">
        프로젝트
        <select
          value={projectId}
          disabled={busy}
          onChange={(e) => {
            setProjectId(e.target.value);
            setFile(null);
            setMessage("");
            setParticipants("");
          }}
        >
          {!projects.length && (
            <option value="">프로젝트를 먼저 만드세요</option>
          )}
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title}
              {p.archived ? " (보관됨)" : ""}
            </option>
          ))}
        </select>
      </label>
      <p className="muted upload-note">
        업로드한 음성은 로그인한 사용자 프로젝트 안에서만 처리됩니다.
      </p>
      {writable && (
        <form
          className="upload-form settings-card"
          onSubmit={(e) => {
            e.preventDefault();
            if (file) void upload(file);
          }}
        >
          <label className="field">
            음성 파일
            <input
              ref={fileInput}
              type="file"
              accept=".mp3,.wav,audio/mpeg,audio/wav"
              disabled={busy}
              onChange={(e) => {
                setFile(e.target.files?.[0] || null);
                setParticipants("");
              }}
            />
          </label>
          <small className="muted">
            MP3/WAV · 최대 {megabytes(limits.max_bytes)} ·{" "}
            {Math.floor(limits.max_seconds / 60)}분
          </small>
          <label className="field">
            참여 인원 (선택)
            <input
              type="number"
              min={1}
              max={100}
              step={1}
              value={participants}
              disabled={busy}
              onChange={(e) => setParticipants(e.target.value)}
            />
          </label>
          <label className="consent-field">
            <input
              type="checkbox"
              checked={consent}
              disabled={busy}
              onChange={(e) => setConsent(e.target.checked)}
            />
            학생 녹음이 아닌 사용 허가 음성입니다.
          </label>
          <div className="upload-actions">
            <button
              className="button primary"
              disabled={!file || !consent || busy}
            >
              업로드
            </button>
            {busy && (
              <button
                type="button"
                className="button secondary"
                onClick={() => controller.current?.abort()}
              >
                전송 중단
              </button>
            )}
            {message && <span role="status">{message}</span>}
          </div>
        </form>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {loading && <p role="status">작업 불러오는 중…</p>}
      {!loading && projectId && !jobs.length && (
        <p className="muted">
          {showArchived ? "보관한 작업이 없습니다." : "업로드한 음성이 없습니다."}
        </p>
      )}
      <div className="upload-jobs">
        {jobs.map((job) => (
          <article
            className="settings-card audio-job"
            key={job.id}
            id={`job-${job.id}`}
          >
            <div className="job-heading">
              <strong>{job.file_name}</strong>
              {job.archived && <span className="tag">보관됨</span>}
              <span className={`tag job-${job.status.toLowerCase()}`}>
                {labels[job.status]}
              </span>
            </div>
            <p className="muted">
              {megabytes(job.size_bytes)}
              {job.audio &&
                ` · ${job.audio.duration_seconds.toFixed(1)}초 · ${job.audio.sample_rate.toLocaleString()} Hz · ${job.audio.channels}채널`}
            </p>
            <small>작업 ID: {job.id}</small>
            {writable && (
              <button
                className="button secondary"
                disabled={
                  busy ||
                  (!job.archived &&
                    ["UPLOADING", "VALIDATING"].includes(job.status))
                }
                title={
                  !job.archived &&
                  ["UPLOADING", "VALIDATING"].includes(job.status)
                    ? "업로드 또는 검증 중에는 목록에서 숨길 수 없습니다."
                    : undefined
                }
                onClick={() => void toggleArchived(job)}
              >
                {job.archived ? "목록에 복원" : "목록에서 숨기기"}
              </button>
            )}
            {job.status === "UPLOADING" && (
              <>
                <progress
                  aria-label={`${job.file_name} 업로드 진행률`}
                  max={job.size_bytes}
                  value={job.uploaded_bytes}
                />
                <span>
                  {Math.floor((job.uploaded_bytes / job.size_bytes) * 100)}%
                </span>
              </>
            )}
            {job.error && <p className="error">{job.error}</p>}
            {job.status === "READY" && (
              <>
                {cloudflareEnabled && <SpeechAnalysisPanel job={job} />}
                <TranscriptionPanel
                  job={job}
                  writable={!!writable}
                  cloudflareEnabled={cloudflareEnabled}
                  onOpenReview={onOpenReview}
                />
              </>
            )}
            {job.status === "UPLOADING" && writable && (
              <div className="resume-actions">
                <label className="field">
                  이어 올릴 원본 파일
                  <input
                    type="file"
                    accept=".mp3,.wav"
                    disabled={busy || !consent}
                    onChange={(e) => {
                      const next = e.target.files?.[0];
                      if (next) void upload(next, job);
                      e.target.value = "";
                    }}
                  />
                </label>
                <button
                  className="button secondary"
                  disabled={busy}
                  onClick={() =>
                    void api
                      .cancelUpload(job)
                      .then(replace)
                      .catch((e) => setError(e.message))
                  }
                >
                  업로드 취소
                </button>
                {job.uploaded_bytes === job.size_bytes && (
                  <button
                    className="button secondary"
                    disabled={busy}
                    onClick={() =>
                      void api
                        .completeUpload(job)
                        .then(replace)
                        .catch((e) => setError(e.message))
                    }
                  >
                    음성 검증
                  </button>
                )}
              </div>
            )}
          </article>
        ))}
      </div>
      {jobs.length === 50 && (
        <p className="muted">최근 50개 작업을 표시합니다.</p>
      )}
    </section>
  );
}
