import { useEffect, useRef, useState } from "react";
import { api } from "../../services/api";
import ComparisonPanel from "../../components/ComparisonPanel";
import CloudflareEstimate from "./CloudflareEstimate";
import type {
  AudioJob,
  ASRPlan,
  ProviderKey,
  ProviderResult,
  RunScenario,
  TranscriptionRun,
  ReviewContext,
} from "../../types";

const names: Record<ProviderKey, string> = {
  cloudflare: "Cloudflare Whisper",
  google: "Google STT V2",
  openrouter: "OpenRouter Qwen",
  clova: "CLOVA Note",
};
type LiveProviderKey = Exclude<ProviderKey, "clova">;
// New live runs use only Cloudflare + Google. The legacy list is kept for
// displaying historical OpenRouter results without starting new calls.
const activeKeys: LiveProviderKey[] = ["cloudflare", "google"];
const legacyKeys: LiveProviderKey[] = ["cloudflare", "google", "openrouter"];
function providerKeys(run?: TranscriptionRun): LiveProviderKey[] {
  return run?.providers.openrouter && run.providers.openrouter.status !== "SKIPPED"
    ? legacyKeys
    : activeKeys;
}
const states = {
  PENDING: "대기",
  RUNNING: "처리 중",
  SUCCEEDED: "완료",
  FAILED: "실패",
  UNKNOWN: "미확정",
  CANCELLED: "취소",
  SKIPPED: "미연결",
};
const runStates = {
  QUEUED: "대기",
  RUNNING: "진행 중",
  SUCCEEDED: "모의 완료",
  PARTIAL: "일부 완료",
  FAILED: "실패",
  CANCELLED: "취소됨",
};
const active = (run?: TranscriptionRun) =>
  !!run && ["QUEUED", "RUNNING"].includes(run.status);
const succeededKeys = (run: TranscriptionRun) =>
  (Object.entries(run.providers) as [ProviderKey, TranscriptionRun["providers"]["cloudflare"]][])
    .filter(([, state]) => state?.status === "SUCCEEDED")
    .map(([key]) => key);
function overallProgress(run: TranscriptionRun) {
  const states = providerKeys(run).map((key) => run.providers[key]);
  const total = states.reduce(
    (sum, state) => sum + (state.total_chunks || 0),
    0,
  );
  const completed = states.reduce((sum, state) => {
    const chunks = state.total_chunks || 0;
    return (
      sum +
      Math.min(
        chunks,
        state.status === "SUCCEEDED"
          ? chunks
          : state.completed_chunks || 0,
      )
    );
  }, 0);
  return {
    completed,
    total,
    percent:
      run.status === "SUCCEEDED"
        ? 100
        : total
          ? Math.floor((completed / total) * 100)
          : 0,
  };
}
const runLabel = (run: TranscriptionRun) =>
  `${run.mode === "live" ? "실제" : "모의"} · ${run.status === "SUCCEEDED" ? "완료" : runStates[run.status]}`;
const hashParams = () =>
  new URLSearchParams(window.location.hash.split("?")[1]);

async function visibleRuns(job: AudioJob) {
  const params = hashParams();
  const requested = params.get("job") === job.id ? params.get("run") : null;
  const response = await api.runs(job.project_id, job.id);
  if (requested && !response.items.some((item) => item.id === requested)) {
    const target = await api.runStatus(job, requested);
    return { items: [target, ...response.items] };
  }
  return response;
}

function LegacyTranscriptionPanel({
  job,
  writable,
  cloudflareEnabled = false,
  onOpenReview,
}: {
  job: AudioJob;
  writable: boolean;
  cloudflareEnabled?: boolean;
  onOpenReview?: (context: ReviewContext) => void;
}) {
  const [open, setOpen] = useState(() => hashParams().get("job") === job.id);
  const [runs, setRuns] = useState<TranscriptionRun[]>([]);
  const [selected, setSelected] = useState(() =>
    hashParams().get("job") === job.id ? hashParams().get("run") || "" : "",
  );
  const [provider, setProvider] = useState<LiveProviderKey>("cloudflare");
  const [scenario, setScenario] = useState<RunScenario>("disagreement");
  const [result, setResult] = useState<ProviderResult | null>(null);
  const [resultKey, setResultKey] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef({ key: "", id: "" });
  const liveRequest = useRef("");
  const [externalConsent, setExternalConsent] = useState(false);
  const [strategy, setStrategy] = useState<"fixed30" | "webrtc_boundary">(
    "fixed30",
  );
  const [vadMode, setVadMode] = useState(1);
  const [selectedPlan, setSelectedPlan] = useState<ASRPlan | null>(null);
  const selection =
    strategy === "webrtc_boundary"
      ? { segmentation_strategy: strategy, vad_mode: vadMode }
      : undefined;
  const planReady = !selection || !!selectedPlan;
  function clearLiveSelection() {
    setSelectedPlan(null);
    setExternalConsent(false);
    liveRequest.current = "";
  }
  const run = runs.find((item) => item.id === selected);
  const status = run?.providers[provider].status;
  const inProgress = runs.some(active);
  const progress = run?.mode === "live" ? overallProgress(run) : null;
  function remember(id: string) {
    const params = new URLSearchParams({
      project: job.project_id,
      job: job.id,
      ...(id ? { run: id } : {}),
    });
    window.history.replaceState(null, "", `#uploads?${params}`);
  }
  useEffect(() => {
    if (!open) return;
    let alive = true;
    setLoading(true);
    setError("");
    void visibleRuns(job)
      .then((response) => {
        if (!alive) return;
        setRuns(response.items);
        setSelected((previous) =>
          response.items.some((item) => item.id === previous)
            ? previous
            : response.items[0]?.id || "",
        );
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
  }, [open, job.project_id, job.id]);
  useEffect(() => {
    if (!open || !inProgress) return;
    let alive = true,
      count = 0;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      if (++count > 40) {
        window.clearInterval(timer);
        return;
      }
      void visibleRuns(job)
        .then((response) => {
          if (alive) setRuns(response.items);
        })
        .catch((e) => {
          if (alive) setError(e.message);
        });
    }, 3000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [open, inProgress, job.project_id, job.id]);
  useEffect(() => {
    setResult(null);
    if (!open || !run || status !== "SUCCEEDED") return;
    let alive = true;
    void api
      .runResult(run, provider)
      .then((data) => {
        if (alive) {
          setResult(data);
          setResultKey(`${selected}:${provider}`);
        }
      })
      .catch((e) => {
        if (alive) setError(e.message);
      });
    return () => {
      alive = false;
    };
  }, [open, selected, provider, status, job.id]);

  function replace(next: TranscriptionRun) {
    setRuns((previous) => [
      next,
      ...previous.filter((item) => item.id !== next.id),
    ]);
    setSelected(next.id);
    remember(next.id);
  }
  async function start(retry = false) {
    setBusy(true);
    setError("");
    const nextScenario = retry ? "success" : scenario;
    const retryOf = retry ? run?.id : undefined;
    const key = `${nextScenario}:${retryOf || ""}`;
    if (pending.current.key !== key)
      pending.current = { key, id: crypto.randomUUID() };
    try {
      replace(
        await api.createRun(job, {
          request_id: pending.current.id,
          scenario: nextScenario,
          ...(retryOf ? { retry_of: retryOf } : {}),
        }),
      );
      pending.current = { key: "", id: "" };
    } catch (e) {
      setError(e instanceof Error ? e.message : "모의 실행 접수 실패");
    } finally {
      setBusy(false);
    }
  }
  async function startLive() {
    if (!externalConsent || !writable || busy || inProgress || !planReady)
      return;
    setBusy(true);
    setError("");
    if (!liveRequest.current) liveRequest.current = crypto.randomUUID();
    try {
      replace(
        selection && selectedPlan
          ? await api.createMultiRun(job, liveRequest.current, {
              ...selection,
              plan_sha256: selectedPlan.sha256,
            })
          : await api.createMultiRun(job, liveRequest.current),
      );
      liveRequest.current = "";
      setExternalConsent(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "실제 전사 접수 실패");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="transcription-panel">
      <button
        className="button secondary"
        aria-expanded={open}
        aria-controls={`transcription-${job.id}`}
        onClick={() => {
          if (!open) remember(selected);
          else if (hashParams().get("job") === job.id)
            window.history.replaceState(
              null,
              "",
              `#uploads?project=${encodeURIComponent(job.project_id)}`,
            );
          setOpen((previous) => !previous);
        }}
      >
        {open
          ? "결과 닫기"
          : cloudflareEnabled
            ? "전사·결과"
            : "모의 전사·결과"}
      </button>
      {open && (
        <div className="transcription-body" id={`transcription-${job.id}`}>
          {cloudflareEnabled && writable && (
            <div className="live-run-controls">
              <label className="field">
                전사 분할
                <select
                  value={strategy}
                  disabled={busy || inProgress}
                  onChange={(e) => {
                    clearLiveSelection();
                    setStrategy(e.target.value as typeof strategy);
                  }}
                >
                  <option value="fixed30">고정 30초</option>
                  <option value="webrtc_boundary">로컬 VAD 경계</option>
                </select>
              </label>
              {selection && (
                <label className="field">
                  VAD 모드
                  <select
                    value={vadMode}
                    disabled={busy || inProgress}
                    onChange={(e) => {
                      clearLiveSelection();
                      setVadMode(Number(e.target.value));
                    }}
                  >
                    {[0, 1, 2, 3].map((mode) => (
                      <option key={mode} value={mode}>
                        {mode}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <CloudflareEstimate
                key={`${job.project_id}:${job.id}:${strategy}:${vadMode}`}
                selection={selection}
                onPrepare={clearLiveSelection}
                onPlan={(plan) => {
                  liveRequest.current = "";
                  setExternalConsent(false);
                  setSelectedPlan(plan);
                }}
                job={job}
                disabled={busy || inProgress}
              />
              <label className="consent-field">
                <input
                  type="checkbox"
                  checked={externalConsent}
                  disabled={busy || inProgress}
                  onChange={(e) => setExternalConsent(e.target.checked)}
                />
                학생 녹음이 아닌 이 음성을 Cloudflare·Google로 보내 전사합니다.
              </label>
              <button
                className="button primary"
                disabled={!externalConsent || busy || inProgress || !planReady}
                onClick={() => void startLive()}
              >
                2개 AI 실제 전사
              </button>
            </div>
          )}
          <button
            className="button secondary"
            disabled={busy || loading}
            onClick={() => {
              setLoading(true);
              setError("");
              void visibleRuns(job)
                .then((response) => {
                  setRuns(response.items);
                  setSelected((previous) =>
                    response.items.some((item) => item.id === previous)
                      ? previous
                      : response.items[0]?.id || "",
                  );
                })
                .catch((e) => setError(e.message))
                .finally(() => setLoading(false));
            }}
          >
            이력 새로고침
          </button>
          {writable && (
            <details
              className="mock-run-options"
              open={cloudflareEnabled ? undefined : true}
            >
              <summary>모의 실행</summary>
              <p className="muted">
                업로드 음성을 읽지 않습니다. 합성 발화로 처리 흐름만 확인합니다.
              </p>
              <div className="mock-run-controls">
                <label className="field">
                  모의 실행 유형
                  <select
                    value={scenario}
                    disabled={busy || inProgress}
                    onChange={(e) => setScenario(e.target.value as RunScenario)}
                  >
                    <option value="disagreement">불일치 예시</option>
                    <option value="success">정상 완료</option>
                    <option value="partial_failure">일부 실패</option>
                    <option value="failure">전체 실패</option>
                    <option value="timeout">시간초과·미확정</option>
                  </select>
                </label>
                <button
                  className="button primary"
                  disabled={busy || inProgress}
                  onClick={() => void start()}
                >
                  모의 실행
                </button>
              </div>
            </details>
          )}
          {loading && <p role="status">모의 실행 불러오는 중…</p>}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {runs.length > 0 && (
            <>
              <label className="field">
                실행 이력
                <select
                  value={selected}
                  onChange={(e) => {
                    setSelected(e.target.value);
                    remember(e.target.value);
                    setError("");
                  }}
                >
                  {runs.map((item) => (
                    <option key={item.id} value={item.id}>
                      {new Date(item.created_at).toLocaleString("ko-KR")} ·{" "}
                      {runLabel(item)}
                    </option>
                  ))}
                </select>
              </label>
              {run && (
                <>
                  <div className="run-summary">
                    <strong>{runLabel(run)}</strong>
                    <span>
                      {run.mode === "mock"
                        ? "외부 ASR 호출 0회"
                        : `외부 ASR 전송 시도 ${run.external_asr_calls}회`}
                    </span>
                    {run.mode === "live" && (
                      <span>
                        제공자별 최대 {run.providers.cloudflare.completed_chunks || 0} /{" "}
                        {run.providers.cloudflare.total_chunks || 0} 조각 저장
                      </span>
                    )}
                    {run.segmentation_plan && (
                      <span>
                        {run.segmentation_plan.strategy === "webrtc_boundary"
                          ? `VAD 모드 ${run.segmentation_plan.vad_mode} · 중첩 0.2초`
                          : "고정 30초 · 중첩 없음"}
                      </span>
                    )}
                    <small>실행 ID: {run.id}</small>
                  </div>
                  {progress && (
                    <div className="transcription-progress">
                      <progress
                        aria-label="전체 전사 진행률"
                        max={100}
                        value={progress.percent}
                      />
                      <span>
                        {progress.percent}%
                        {progress.total > 0 &&
                          ` · ASR 조각 ${progress.completed} / ${progress.total}`}
                      </span>
                    </div>
                  )}
                  <div className="provider-tabs" aria-label="제공자 결과">
                    {providerKeys(run).map((key) => (
                      <button
                        key={key}
                        className={`button ${provider === key ? "primary" : "secondary"}`}
                        aria-pressed={provider === key}
                        onClick={() => {
                          setProvider(key);
                          setError("");
                        }}
                      >
                        {names[key]} · {states[run.providers[key].status]}
                      </button>
                    ))}
                  </div>
                  {!active(run) && (
                    <ComparisonPanel
                      key={run.id}
                      context={{
                        project_id: job.project_id,
                        job_id: job.id,
                        run_id: run.id,
                      }}
                    />
                  )}
                  {succeededKeys(run).length > 0 &&
                    onOpenReview && (
                      <button
                        className="button primary"
                        onClick={() =>
                          onOpenReview({
                            project_id: job.project_id,
                            job_id: job.id,
                            run_id: run.id,
                          })
                        }
                      >
                        편집기에서 열기
                      </button>
                    )}
                  {run.providers[provider].inherited &&
                    run.providers[provider].status === "SUCCEEDED" && (
                      <p className="muted">이전 성공 결과 유지</p>
                    )}
                  {run.providers[provider].error_code && (
                    <p className="error">
                      {run.providers[provider].status === "UNKNOWN"
                        ? "접수·결과 미확정 — 자동 재호출하지 않습니다."
                        : run.mode === "mock"
                          ? "모의 제공자 실패"
                          : `${names[provider]} 전사 중단`}{" "}
                      ({run.providers[provider].error_code})
                    </p>
                  )}
                  {result && resultKey === `${selected}:${provider}` && (
                    <div className="provider-result">
                      <strong>
                        {run.mode === "mock"
                          ? "합성 전사문 · 실제 음성 인식 결과 아님"
                          : `${names[provider]} 실제 전사 · 검토 필요`}
                      </strong>
                      {!!result.overlap_review?.candidates.length && (
                        <p role="status">
                          경계 중복 후보{" "}
                          {result.overlap_review.candidates.length}개 · 자동
                          삭제 없이 원문을 보존했습니다. 편집기에서 해당 경계를
                          듣고 검토하세요.
                        </p>
                      )}
                      <pre>{result.transcript.text || "반환된 발화 없음"}</pre>
                      <details>
                        <summary>
                          {run.mode === "mock"
                            ? "원본 모의 응답"
                            : "원본 제공자 응답"}
                        </summary>
                        <pre>{JSON.stringify(result.raw, null, 2)}</pre>
                      </details>
                    </div>
                  )}
                  {writable &&
                    run.mode === "mock" &&
                    ["PARTIAL", "FAILED"].includes(run.status) &&
                    providerKeys(run).some(
                      (key) => run.providers[key].status === "FAILED",
                    ) && (
                      <button
                        className="button secondary"
                        disabled={busy || inProgress}
                        onClick={() => void start(true)}
                      >
                        실패 제공자만 모의 재시도
                      </button>
                    )}
                  {writable && active(run) && (
                    <button
                      className="button secondary"
                      disabled={busy || run.cancel_requested}
                      onClick={() => {
                        setBusy(true);
                        void api
                          .cancelRun(run)
                          .then(replace)
                          .catch((e) => setError(e.message))
                          .finally(() => setBusy(false));
                      }}
                    >
                      {run.cancel_requested ? "취소 요청됨" : "실행 취소"}
                    </button>
                  )}
                </>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}

function LiveTranscriptionPanel({
  job,
  writable,
  onOpenReview,
}: {
  job: AudioJob;
  writable: boolean;
  onOpenReview?: (context: ReviewContext) => void;
}) {
  const [runs, setRuns] = useState<TranscriptionRun[]>([]);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [strategy, setStrategy] = useState<"fixed30" | "webrtc_boundary">(
    "fixed30",
  );
  const [vadMode, setVadMode] = useState(1);
  const [selectedPlan, setSelectedPlan] = useState<ASRPlan | null>(null);
  const requestId = useRef("");
  const run = runs[0];
  const inProgress = active(run);
  const progress = run ? overallProgress(run) : null;
  const selection =
    strategy === "webrtc_boundary"
      ? { segmentation_strategy: strategy, vad_mode: vadMode }
      : undefined;
  const planReady = !selection || !!selectedPlan;
  const successful = run ? succeededKeys(run) : [];
  const hasEditableResult = successful.length > 0;
  const successfulProviderCount = successful.length;

  useEffect(() => {
    let alive = true;
    const load = () => visibleRuns(job)
      .then((response) => { if (alive) setRuns(response.items); })
      .catch((cause) => { if (alive) setError(cause.message); });
    void load();
    const timer = window.setInterval(() => {
      if (!document.hidden && active(runs[0])) void load();
    }, 3000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [job.project_id, job.id, run?.status]);

  function clearSelection() {
    setSelectedPlan(null);
    setConsent(false);
    requestId.current = "";
  }

  async function start() {
    if (!consent || !writable || busy || inProgress || !planReady) return;
    setBusy(true);
    setError("");
    if (!requestId.current) requestId.current = crypto.randomUUID();
    try {
      const next = await api.createMultiRun(
        job,
        requestId.current,
        selection && selectedPlan
          ? { ...selection, plan_sha256: selectedPlan.sha256 }
          : undefined,
      );
      setRuns((previous) => [next, ...previous.filter((item) => item.id !== next.id)]);
      requestId.current = "";
      setConsent(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "전사를 시작하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  const allSucceeded = !!run && providerKeys(run).every((key) => run.providers[key].status === "SUCCEEDED");
  return (
    <section className="transcription-panel core-transcription">
      {writable && !inProgress && !allSucceeded && (
        <>
          <div className="live-run-controls">
            <h3>ASR 전처리·분할 계획</h3>
            <p className="muted">
              전처리는 이 서버에서만 분석합니다. 원본과 무음은 제거·수정하지
              않으며, VAD 경계 선택이 전사 시간 단축을 보장하지는 않습니다.
            </p>
            <label className="field">
              전사 분할
              <select
                value={strategy}
                disabled={busy || inProgress}
                onChange={(event) => {
                  clearSelection();
                  setStrategy(event.target.value as typeof strategy);
                }}
              >
                <option value="fixed30">고정 30초</option>
                <option value="webrtc_boundary">로컬 VAD 경계</option>
              </select>
            </label>
            {selection && (
              <label className="field">
                VAD 모드
                <select
                  value={vadMode}
                  disabled={busy || inProgress}
                  onChange={(event) => {
                    clearSelection();
                    setVadMode(Number(event.target.value));
                  }}
                >
                  {[0, 1, 2, 3].map((mode) => (
                    <option key={mode} value={mode}>
                      {mode}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <CloudflareEstimate
              key={`${job.project_id}:${job.id}:${strategy}:${vadMode}`}
              selection={selection}
              onPrepare={clearSelection}
              onPlan={(plan) => {
                requestId.current = "";
                setConsent(false);
                setSelectedPlan(plan);
              }}
              job={job}
              disabled={busy || inProgress}
            />
          </div>
          <label className="consent-field">
            <input type="checkbox" checked={consent} disabled={busy} onChange={(event) => setConsent(event.target.checked)} />
            이 음성을 Cloudflare·Google에 전송할 권한과 동의를 확인했습니다.
          </label>
          <button className="button primary" disabled={!consent || busy || !planReady} onClick={() => void start()}>
            {busy ? "접수 중…" : "2개 AI 전사 시작"}
          </button>
        </>
      )}
      {error && <p className="error" role="alert">{error}</p>}
      {run && (
        <div className="core-run-status">
          <strong>{runLabel(run)}</strong>
          <div className="provider-tabs" aria-label="ASR 진행 상태">
            {providerKeys(run).map((key) => (
              <span key={key} className={`tag ${run.providers[key].status === "SUCCEEDED" ? "green" : ""}`}>
                {names[key]} · {states[run.providers[key].status]}
              </span>
            ))}
          </div>
          {inProgress && <p role="status">세 모델이 독립적으로 전사 중입니다. 이 화면에서 상태가 갱신됩니다.</p>}
          {run.mode === "live" && progress && (
            <div className="transcription-progress">
              <progress
                aria-label="전체 전사 진행률"
                max={100}
                value={progress.percent}
              />
              <span>
                {progress.percent}%
                {progress.total > 0 &&
                  ` · ASR 조각 ${progress.completed} / ${progress.total}`}
              </span>
            </div>
          )}
          {run.status === "PARTIAL" && hasEditableResult && (
            <p role="status">
              일부 제공자만 완료되었습니다. 편집기는 {names[successful[0]]} 저장 결과를
              기준으로 열고, 완료된 다른 결과를 후보로 함께 표시합니다.
            </p>
          )}
          {!inProgress && successfulProviderCount >= 2 && (
            <ComparisonPanel
              key={run.id}
              context={{
                project_id: job.project_id,
                job_id: job.id,
                run_id: run.id,
              }}
            />
          )}
          {hasEditableResult && onOpenReview && (
            <button className="button primary" onClick={() => onOpenReview({
              project_id: job.project_id, job_id: job.id, run_id: run.id,
            })}>
              성공 결과 편집
            </button>
          )}
          {writable && inProgress && (
            <button className="button secondary" disabled={busy || run.cancel_requested} onClick={() => {
              setBusy(true);
              void api.cancelRun(run)
                .then((next) => setRuns((previous) => [next, ...previous.filter((item) => item.id !== next.id)]))
                .catch((cause) => setError(cause.message))
                .finally(() => setBusy(false));
            }}>
              {run.cancel_requested ? "취소 요청됨" : "전사 취소"}
            </button>
          )}
        </div>
      )}
    </section>
  );
}

export default function TranscriptionPanel(props: {
  job: AudioJob;
  writable: boolean;
  cloudflareEnabled?: boolean;
  onOpenReview?: (context: ReviewContext) => void;
}) {
  return props.cloudflareEnabled && import.meta.env.VITE_AUTH_MODE === "firebase"
    ? <LiveTranscriptionPanel job={props.job} writable={props.writable} onOpenReview={props.onOpenReview} />
    : <LegacyTranscriptionPanel {...props} />;
}
