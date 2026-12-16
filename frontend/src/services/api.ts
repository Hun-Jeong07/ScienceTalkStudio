import type {
  RetentionPolicy,
  RetentionState,
  RetentionPreview,
  RetentionAudit,
  RetentionCategory,
  DeletionRequest,
} from "../types/retention";
import type {
  DuplicateReport,
  DuplicateDecision,
  DuplicateRestoration,
} from "../types";
import type { ASRSelection } from "../types";
import type { BatchRestore } from "../types";
import type { AudioContext } from "../types";
import type { SpeechActivityReport } from "../types/audio-coverage";
import type { DeletedUtterances, SelectedRestore } from "../types";
import type {
  AppUser,
  AudioJob,
  TranscriptionRun,
  RunScenario,
  ProviderKey,
  ProviderResult,
  AuthMode,
  Member,
  Project,
  Segment,
  SegmentDraft,
  System,
  Transcript,
  ReviewContext,
  ReviewEvent,
  AudioWaveform,
  ClovaImportPreview,
  StructureResult,
} from "../types";
import { getToken } from "./auth-token";
import { originalAudioUrl } from "./audio-range";
import type {
  PipelineOptions,
  PipelinePreview,
  PipelineSave,
  PipelineReport,
  PipelinePage,
} from "../types/validation-pipeline";
import type {
  EvaluationInput,
  EvaluationSources,
  EvaluationResult as ResearchEvaluationResult,
  EvaluationReport,
  EvaluationPage,
} from "../types/research-evaluation";
import type { WorkPage } from "../types/dashboard";
import type { AccessPage, AuditView } from "../types/access-audit";
import type {
  StudyCondition,
  TimingSession,
  TimingPage,
  TimingCommand,
  TimingHistory,
  TimingActive,
} from "../types/study-timing";
import type {
  SnapshotInput,
  SnapshotPage,
  SnapshotRow,
  SnapshotView,
  SnapshotHistory,
} from "../types/snapshots";
import type {
  CloudflareEstimate,
  MetadataKind,
  MetadataPage,
  OperationsDashboard,
  PolicySnapshot,
  PolicyRequest,
  PolicyEvent,
} from "../types/operations";
import type { ComparisonReport, EvaluationResult } from "../types/validation";
import type { AudioCoverage } from "../types/audio-coverage";
import type { ManualAddition } from "./manual-addition";
import type { TermOptions, TermStatistics } from "../types/term-statistics";
import type {
  ScienceCatalog,
  CatalogFile,
  CatalogImport,
  CatalogPreviewResult,
  CatalogReceipt,
  CatalogMeta,
  CatalogMatchInput,
  ScienceMatches,
} from "../types/science-terms";
const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
async function response(
  path: string,
  init: RequestInit = {},
  refresh = false,
): Promise<Response> {
  const token = await getToken(refresh);
  const result = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });
  if (result.status === 401 && token && !refresh)
    return response(path, init, true);
  if (!result.ok) {
    const error = await result.json().catch(() => ({}));
    if (result.status === 401 && token)
      window.dispatchEvent(new Event("sciencetalk:unauthorized"));
    throw new ApiError(
      typeof error.detail === "string"
        ? error.detail
        : `요청 실패 (${result.status})`,
      result.status,
    );
  }
  return result;
}
async function request<T>(path: string, init: RequestInit = {}) {
  return (await response(path, init)).json() as Promise<T>;
}
const body = (data: unknown) => JSON.stringify(data);
const reviewPath = (run: ReviewContext) =>
  `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${encodeURIComponent(run.job_id)}/runs/${encodeURIComponent(run.run_id)}/transcript`;
const snapshotsPath = (run: ReviewContext) =>
  reviewPath(run).replace(/\/transcript$/, "/snapshots");
const timingPath = (run: ReviewContext) =>
  reviewPath(run).replace(/\/transcript$/, "/study-sessions");
const evaluationPath = (run: ReviewContext) =>
  reviewPath(run).replace(/\/transcript$/, "/evaluation");
const pipelinePath = (run: ReviewContext) =>
  reviewPath(run).replace(/\/transcript$/, "/validation");
async function downloadFile(
  path: string,
  filename: string,
  signal?: AbortSignal,
): Promise<{ url: string; filename: string } | undefined> {
  const result = await response(path, { signal });
  const blob = await result.blob();
  if (signal?.aborted) return;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  return { url, filename };
}
export const api = {
  previewClovaImport: (run: ReviewContext, file: File, signal?: AbortSignal) =>
    request<ClovaImportPreview>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${encodeURIComponent(run.job_id)}/runs/${encodeURIComponent(run.run_id)}/clova-import/preview`,
      {
        method: "POST",
        body: file,
        headers: { "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" },
        signal,
      },
    ),
  confirmClovaImport: (
    run: ReviewContext,
    file: File,
    preview: ClovaImportPreview,
    sheet: string,
  ) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${encodeURIComponent(run.job_id)}/runs/${encodeURIComponent(run.run_id)}/clova-import/confirm?sheet=${encodeURIComponent(sheet)}`,
      {
        method: "POST",
        body: file,
        headers: {
          "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          "X-ScienceTalk-Workbook-SHA256": preview.workbook_sha256,
          "X-ScienceTalk-Source-SHA256": preview.source_audio_sha256,
          "X-ScienceTalk-Same-Recording": "confirmed",
        },
      },
    ),
  previewPipeline: (
    run: ReviewContext,
    input: PipelineOptions,
    signal?: AbortSignal,
  ) =>
    request<PipelinePreview>(`${pipelinePath(run)}/preview`, {
      method: "POST",
      body: body(input),
      signal,
    }),
  savePipeline: (
    run: ReviewContext,
    input: PipelineSave,
    signal?: AbortSignal,
  ) =>
    request<PipelineReport>(`${pipelinePath(run)}/reports`, {
      method: "POST",
      body: body(input),
      signal,
    }),
  pipelineReports: (run: ReviewContext, cursor = "", signal?: AbortSignal) =>
    request<PipelinePage>(
      `${pipelinePath(run)}/reports?cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  pipelineReport: (run: ReviewContext, id: string, signal?: AbortSignal) =>
    request<PipelineReport>(
      `${pipelinePath(run)}/reports/${encodeURIComponent(id)}`,
      { signal },
    ),
  exportPipeline: (
    run: ReviewContext,
    id: string,
    format: "json" | "csv",
    signal?: AbortSignal,
  ) =>
    downloadFile(
      `${pipelinePath(run)}/reports/${encodeURIComponent(id)}/export?format=${format}`,
      `sciencetalk-validation-${id}.${format}`,
      signal,
    ),
  evaluationSources: (
    run: ReviewContext,
    signal?: AbortSignal,
    validationId = "",
  ) =>
    request<EvaluationSources>(
      `${evaluationPath(run)}/sources${validationId ? `?validation_report_id=${encodeURIComponent(validationId)}` : ""}`,
      { signal },
    ),
  previewEvaluation: (
    run: ReviewContext,
    input: EvaluationInput,
    signal?: AbortSignal,
  ) =>
    request<ResearchEvaluationResult>(`${evaluationPath(run)}/preview`, {
      method: "POST",
      body: body(input),
      signal,
    }),
  saveEvaluation: (
    run: ReviewContext,
    input: EvaluationInput,
    signal?: AbortSignal,
  ) =>
    request<EvaluationReport>(`${evaluationPath(run)}/reports`, {
      method: "POST",
      body: body(input),
      signal,
    }),
  evaluationReports: (run: ReviewContext, cursor = "", signal?: AbortSignal) =>
    request<EvaluationPage>(
      `${evaluationPath(run)}/reports?cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  evaluationReport: (run: ReviewContext, id: string, signal?: AbortSignal) =>
    request<EvaluationReport>(
      `${evaluationPath(run)}/reports/${encodeURIComponent(id)}`,
      { signal },
    ),
  exportEvaluation: (
    run: ReviewContext,
    id: string,
    format: "json" | "csv" | "zip" | "evidence",
    signal?: AbortSignal,
  ) =>
    downloadFile(
      `${evaluationPath(run)}/reports/${encodeURIComponent(id)}/export?format=${format}`,
      `sciencetalk-evaluation-${id}.${format === "evidence" ? "validation.json" : format}`,
      signal,
    ),
  accessAudit: (
    scope: "mine" | "admin",
    view: AuditView,
    cursor = "",
    signal?: AbortSignal,
  ) =>
    request<AccessPage>(
      `/api/v1/${scope === "admin" ? "admin/access-audit" : "access-audit/mine"}?view=${view}&cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  dashboardWork: (archived: boolean, cursor = "", signal?: AbortSignal) =>
    request<WorkPage>(
      `/api/v1/dashboard/work?archived=${archived}&cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  studyTimings: (run: ReviewContext, cursor = "", signal?: AbortSignal) =>
    request<TimingPage>(
      `${timingPath(run)}?cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  startTiming: (
    run: ReviewContext,
    input: { request_id: string; condition: StudyCondition },
  ) =>
    request<TimingSession>(timingPath(run), {
      method: "POST",
      body: body(input),
    }),
  changeTiming: (run: ReviewContext, id: string, input: TimingCommand) =>
    request<TimingSession>(`${timingPath(run)}/${encodeURIComponent(id)}`, {
      method: "POST",
      body: body(input),
    }),
  timingHistory: (
    run: ReviewContext,
    id: string,
    cursor = "",
    signal?: AbortSignal,
  ) =>
    request<TimingHistory>(
      `${timingPath(run)}/${encodeURIComponent(id)}/history?cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  ownTiming: (signal?: AbortSignal) =>
    request<{ active: TimingActive | null }>("/api/v1/study-active", {
      signal,
    }),
  pauseOwnTiming: (input: {
    request_id: string;
    expected_revision: number;
    project_id: string;
    job_id: string;
    run_id: string;
    session_id: string;
  }) =>
    request<TimingActive>("/api/v1/study-active/pause", {
      method: "POST",
      body: body(input),
    }),
  snapshots: (run: ReviewContext, cursor = "", signal?: AbortSignal) =>
    request<SnapshotPage>(
      `${snapshotsPath(run)}?cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  snapshot: (run: ReviewContext, id: string, signal?: AbortSignal) =>
    request<SnapshotView>(`${snapshotsPath(run)}/${encodeURIComponent(id)}`, {
      signal,
    }),
  createSnapshot: (run: ReviewContext, input: SnapshotInput) =>
    request<SnapshotRow>(snapshotsPath(run), {
      method: "POST",
      body: body(input),
    }),
  resumeSnapshot: (run: ReviewContext, id: string) =>
    request<SnapshotRow>(
      `${snapshotsPath(run)}/${encodeURIComponent(id)}/resume`,
      { method: "POST" },
    ),
  cancelSnapshot: (run: ReviewContext, id: string, revision: number) =>
    request<SnapshotRow>(
      `${snapshotsPath(run)}/${encodeURIComponent(id)}/cancel`,
      { method: "POST", body: body({ expected_revision: revision }) },
    ),
  snapshotHistory: (
    run: ReviewContext,
    id: string,
    offset = 0,
    signal?: AbortSignal,
  ) =>
    request<SnapshotHistory>(
      `${snapshotsPath(run)}/${encodeURIComponent(id)}/history?offset=${offset}`,
      { signal },
    ),
  downloadSnapshot: (
    run: ReviewContext,
    id: string,
    format: "txt" | "csv" | "json" | "zip",
    signal?: AbortSignal,
  ) =>
    downloadFile(
      `${snapshotsPath(run)}/${encodeURIComponent(id)}/export?format=${format}`,
      `sciencetalk-snapshot-${id}.${format}`,
      signal,
    ),
  operations: (month: string, signal?: AbortSignal) =>
    request<OperationsDashboard>(
      `/api/v1/admin/operations?month=${encodeURIComponent(month)}`,
      { signal },
    ),
  operationsPage: (kind: MetadataKind, cursor: string, signal?: AbortSignal) =>
    request<MetadataPage>(
      `/api/v1/admin/operations/pages?kind=${kind}&cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  usagePolicy: () => request<PolicySnapshot>("/api/v1/admin/operations/policy"),
  saveUsagePolicy: (data: PolicyRequest) =>
    request<{ revision: number; request_id: string; created_at: string }>(
      "/api/v1/admin/operations/policy",
      { method: "PUT", body: body(data) },
    ),
  usagePolicyHistory: (offset = 0) =>
    request<{ items: PolicyEvent[]; next_offset: number | null }>(
      `/api/v1/admin/operations/policy/history?offset=${offset}`,
    ),
  retentionPolicy: (signal?: AbortSignal) =>
    request<RetentionPolicy>("/api/v1/retention-policy", { signal }),
  saveRetentionPolicy: (data: {
    request_id: string;
    expected_revision: number;
    reason: string;
    policy: RetentionPolicy["policy"];
  }) =>
    request<RetentionPolicy>("/api/v1/admin/retention-policy", {
      method: "PUT",
      body: body(data),
    }),
  retentionPolicyHistory: (cursor = "") =>
    request<{ items: RetentionAudit[]; next_cursor: string | null }>(
      `/api/v1/admin/retention-policy/history?cursor=${encodeURIComponent(cursor)}`,
    ),
  retentionState: (
    job: Pick<AudioJob, "project_id" | "id">,
    signal?: AbortSignal,
  ) =>
    request<RetentionState>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/retention`,
      { signal },
    ),
  saveRetentionHold: (
    job: Pick<AudioJob, "project_id" | "id">,
    data: {
      request_id: string;
      expected_revision: number;
      reason: string;
      active: boolean;
    },
  ) =>
    request<RetentionState["hold"]>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/retention/hold`,
      { method: "PUT", body: body(data) },
    ),
  retentionHoldHistory: (
    job: Pick<AudioJob, "project_id" | "id">,
    cursor = "",
  ) =>
    request<{ items: RetentionAudit[]; next_cursor: string | null }>(
      `/api/v1/projects/${job.project_id}/jobs/${job.id}/retention/hold/history?cursor=${encodeURIComponent(cursor)}`,
    ),
  retentionPreview: (
    job: Pick<AudioJob, "project_id" | "id">,
    categories: RetentionCategory[],
    signal?: AbortSignal,
  ) =>
    request<RetentionPreview>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/retention/preview`,
      { method: "POST", body: body({ categories }), signal },
    ),
  createDeletionRequest: (
    job: Pick<AudioJob, "project_id" | "id">,
    data: {
      request_id: string;
      preview_token: string;
      categories: RetentionCategory[];
      reason: DeletionRequest["reason"];
      reference: string;
    },
  ) =>
    request<DeletionRequest>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/deletion-requests`,
      { method: "POST", body: body(data) },
    ),
  deletionRequests: (
    job: Pick<AudioJob, "project_id" | "id">,
    cursor = "",
    signal?: AbortSignal,
  ) =>
    request<{ items: DeletionRequest[]; next_cursor: string | null }>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/deletion-requests?cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  withdrawDeletionRequest: (
    row: DeletionRequest,
    data: {
      request_id: string;
      expected_revision: number;
      reason: string;
      action: "withdraw";
    },
  ) =>
    request<DeletionRequest>(
      `/api/v1/projects/${row.project_id}/jobs/${row.job_id}/deletion-requests/${row.id}/withdraw`,
      { method: "POST", body: body(data) },
    ),
  deletionHistory: (row: DeletionRequest, admin = false) =>
    request<{ items: RetentionAudit[]; truncated: boolean }>(
      `/api/v1/${admin ? "admin/" : ""}projects/${row.project_id}/jobs/${row.job_id}/deletion-requests/${row.id}/history`,
    ),
  adminDeletionRequests: (cursor = "", signal?: AbortSignal) =>
    request<{ items: DeletionRequest[]; next_cursor: string | null }>(
      `/api/v1/admin/deletion-requests?cursor=${encodeURIComponent(cursor)}`,
      { signal },
    ),
  adminDeletionPreview: (row: DeletionRequest, signal?: AbortSignal) =>
    request<RetentionPreview>(
      `/api/v1/admin/projects/${row.project_id}/jobs/${row.job_id}/deletion-requests/${row.id}/preview`,
      { method: "POST", signal },
    ),
  decideDeletionRequest: (
    row: DeletionRequest,
    data: {
      request_id: string;
      expected_revision: number;
      reason: string;
      action: "approve" | "reject";
      preview_token: string | null;
    },
  ) =>
    request<DeletionRequest>(
      `/api/v1/admin/projects/${row.project_id}/jobs/${row.job_id}/deletion-requests/${row.id}/decision`,
      { method: "POST", body: body(data) },
    ),
  cloudflareEstimate: (
    job: Pick<AudioJob, "project_id" | "id">,
    signal?: AbortSignal,
    selection?: Pick<ASRSelection, "segmentation_strategy" | "vad_mode">,
  ) =>
    request<CloudflareEstimate>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${encodeURIComponent(job.id)}/cloudflare-estimate${selection ? `?segmentation_strategy=${selection.segmentation_strategy}&vad_mode=${selection.vad_mode}` : ""}`,
      { signal },
    ),
  scienceCatalog: (signal?: AbortSignal) =>
    request<ScienceCatalog>("/api/v1/science-terms", { signal }),
  previewScienceCatalog: (data: CatalogFile) =>
    request<CatalogPreviewResult>("/api/v1/admin/science-terms/preview", {
      method: "POST",
      body: body(data),
    }),
  importScienceCatalog: (data: CatalogImport) =>
    request<CatalogReceipt>("/api/v1/admin/science-terms/import", {
      method: "POST",
      body: body(data),
    }),
  restoreScienceCatalog: (data: {
    request_id: string;
    expected_revision: number;
    version_id: string;
  }) =>
    request<CatalogReceipt>("/api/v1/admin/science-terms/restore", {
      method: "POST",
      body: body(data),
    }),
  scienceCatalogHistory: (offset = 0) =>
    request<{ items: CatalogMeta[]; next_offset: number | null }>(
      `/api/v1/admin/science-terms/history?offset=${offset}`,
    ),
  scienceCatalogVersion: (id: string) =>
    request<ScienceCatalog>(
      `/api/v1/admin/science-terms/versions/${encodeURIComponent(id)}`,
    ),
  downloadScienceCatalog: (format: "csv" | "json", versionId?: string) =>
    downloadFile(
      `/api/v1/admin/science-terms/export?format=${format}${versionId ? `&version_id=${encodeURIComponent(versionId)}` : ""}`,
      `science-terms.${format}`,
    ),
  matchScienceTerms: (
    run: ReviewContext,
    data: CatalogMatchInput,
    signal?: AbortSignal,
  ) =>
    request<ScienceMatches>(`${reviewPath(run)}/science-terms`, {
      method: "POST",
      body: body(data),
      signal,
    }),
  termStatistics: (
    run: ReviewContext,
    options: TermOptions,
    signal?: AbortSignal,
  ) =>
    request<TermStatistics>(`${reviewPath(run)}/term-statistics`, {
      method: "POST",
      body: body(options),
      signal,
    }),
  speechActivity: (job: AudioContext, vad_mode: number, signal: AbortSignal) =>
    request<SpeechActivityReport>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${encodeURIComponent(job.job_id)}/speech-analysis`,
      { method: "POST", body: body({ vad_mode }), signal },
    ),
  waveform: (run: AudioContext, signal: AbortSignal) =>
    request<AudioWaveform>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${encodeURIComponent(run.job_id)}/waveform`,
      { signal },
    ),
  originalAudio: (run: AudioContext, signal?: AbortSignal) =>
    originalAudioUrl(run.project_id, run.job_id, base, signal),
  runTranscript: (run: ReviewContext) => request<Transcript>(reviewPath(run)),
  saveRunSegment: (
    run: ReviewContext,
    segmentId: string,
    draft: SegmentDraft,
    requestId: string,
  ) =>
    request<Segment>(
      `${reviewPath(run)}/segments/${encodeURIComponent(segmentId)}`,
      { method: "PATCH", body: body({ ...draft, request_id: requestId }) },
    ),
  renameRunSpeaker: (
    run: ReviewContext,
    data: {
      request_id: string;
      speaker_id?: string;
      from_speaker: string;
      to_speaker: string;
      segment_revisions: Record<string, number>;
    },
  ) =>
    request<Transcript>(`${reviewPath(run)}/speakers/rename`, {
      method: "POST",
      body: body(data),
    }),
  speakerIdentityPreview: (
    run: ReviewContext,
    data: { operation: "MERGE" | "SPLIT"; source_speaker_id: string; target_speaker_id: string; segment_ids?: string[] },
  ) => request<{ affected_segment_ids: string[]; affected_count: number; can_apply: boolean }>(`${reviewPath(run)}/speakers/identity/preview`, { method: "POST", body: body(data) }),
  changeSpeakerIdentity: (
    run: ReviewContext,
    data: { request_id: string; operation: "MERGE" | "SPLIT"; source_speaker_id: string; target_speaker_id: string; segment_ids?: string[]; segment_revisions: Record<string, number> },
  ) => request<Transcript>(`${reviewPath(run)}/speakers/identity`, { method: "POST", body: body(data) }),
  replaySpeakerIdentity: (
    run: ReviewContext,
    direction: "undo" | "redo",
    data: { request_id: string; target_event_id: string; segment_revisions: Record<string, number> },
  ) => request<Transcript>(`${reviewPath(run)}/speakers/identity/${direction}`, { method: "POST", body: body(data) }),
  runHistory: (run: ReviewContext, offset = 0) =>
    request<{ items: ReviewEvent[]; next_offset: number | null }>(
      `${reviewPath(run)}/history?offset=${offset}`,
    ),
  clovaMatches: (run: ReviewContext, signal?: AbortSignal) =>
    request<import("../types").ClovaAlignment>(`${reviewPath(run)}/clova-matches`, { signal }),
  saveClovaMatches: (
    run: ReviewContext,
    data: { request_id: string; expected_revision: number; links: Record<string, string[]>; unlinked_sentence_ids: string[] },
    signal?: AbortSignal,
  ) => request<import("../types").ClovaAlignment>(`${reviewPath(run)}/clova-matches`, { method: "POST", body: body(data), signal }),
  reviewQuality: (run: ReviewContext, signal?: AbortSignal) =>
    request<import("../types").QualityReport>(`${reviewPath(run)}/quality`, { signal }),
  splitSegment: (
    run: ReviewContext,
    data: {
      request_id: string;
      structure_revision: number;
      segment_id: string;
      revision: number;
      text_offset: number;
      split_ms: number | null;
    },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/split`, {
      method: "POST",
      body: body(data),
    }),
  mergeSegments: (
    run: ReviewContext,
    data: {
      request_id: string;
      structure_revision: number;
      left_id: string;
      right_id: string;
      left_revision: number;
      right_revision: number;
      separator: "" | " " | "\n";
      speaker: string;
    },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/merge`, {
      method: "POST",
      body: body(data),
    }),
  downloadRun: (run: ReviewContext, format: "txt" | "csv" | "json") =>
    downloadFile(
      `${reviewPath(run)}/export?format=${format}`,
      `sciencetalk-${run.run_id}.${format}`,
    ),
  audioCoverage: (
    run: ReviewContext,
    threshold: Exclude<AudioCoverage["threshold_db"], null>,
    signal: AbortSignal,
    options?: { method: "webrtc_vad"; vad_mode: 0 | 1 | 2 | 3 },
  ) =>
    request<AudioCoverage>(`${reviewPath(run)}/coverage`, {
      method: "POST",
      body: body({ threshold_db: threshold, ...options }),
      signal,
    }),
  insertSegment: (run: ReviewContext, data: ManualAddition) =>
    request<StructureResult>(`${reviewPath(run)}/insert`, {
      method: "POST",
      body: body(data),
    }),
  deleteSegment: (
    run: ReviewContext,
    data: {
      request_id: string;
      structure_revision: number;
      segment_id: string;
      revision: number;
    },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/delete`, {
      method: "POST",
      body: body(data),
    }),
  duplicateCandidates: (run: ReviewContext, signal?: AbortSignal) =>
    request<DuplicateReport>(`${reviewPath(run)}/duplicates`, { signal }),
  resolveDuplicate: (
    run: ReviewContext,
    data: DuplicateDecision & { request_id: string },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/duplicates/resolve`, {
      method: "POST",
      body: body(data),
    }),
  restoreDuplicate: (
    run: ReviewContext,
    data: DuplicateRestoration & { request_id: string },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/duplicates/restore`, {
      method: "POST",
      body: body(data),
    }),
  deletedSegments: (run: ReviewContext, signal?: AbortSignal) =>
    request<DeletedUtterances>(`${reviewPath(run)}/deleted`, { signal }),
  restoreSegment: (
    run: ReviewContext,
    data: SelectedRestore & { request_id: string },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/restore`, {
      method: "POST",
      body: body(data),
    }),
  restoreSegments: (
    run: ReviewContext,
    data: BatchRestore & { request_id: string },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/restore-batch`, {
      method: "POST",
      body: body(data),
    }),
  undoStructure: (
    run: ReviewContext,
    data: {
      request_id: string;
      structure_revision: number;
      target_event_id: string;
    },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/undo`, {
      method: "POST",
      body: body(data),
    }),
  redoStructure: (
    run: ReviewContext,
    data: {
      request_id: string;
      structure_revision: number;
      target_event_id: string;
    },
  ) =>
    request<StructureResult>(`${reviewPath(run)}/redo`, {
      method: "POST",
      body: body(data),
    }),
  createCloudflareRun: (
    job: AudioJob,
    requestId: string,
    selection?: ASRSelection,
  ) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/runs/cloudflare`,
      {
        method: "POST",
        body: body({
          request_id: requestId,
          consent: "cloudflare_authorized_non_student",
          ...selection,
        }),
      },
    ),
  createMultiRun: (
    job: AudioJob,
    requestId: string,
    selection?: ASRSelection,
  ) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/runs/multi`,
      {
        method: "POST",
        body: body({
          request_id: requestId,
          consent: "two_asr_authorized_non_student",
          ...selection,
        }),
      },
    ),
  runs: (project: string, job: string) =>
    request<{ items: TranscriptionRun[] }>(
      `/api/v1/projects/${encodeURIComponent(project)}/jobs/${job}/runs`,
    ),
  createRun: (
    job: AudioJob,
    data: { request_id: string; scenario: RunScenario; retry_of?: string },
    signal?: AbortSignal,
  ) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/runs`,
      { method: "POST", body: body(data), signal },
    ),
  runStatus: (job: AudioJob, runId: string, signal?: AbortSignal) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/runs/${runId}`,
      { signal },
    ),
  cancelRun: (run: TranscriptionRun) =>
    request<TranscriptionRun>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${run.job_id}/runs/${run.id}/cancel`,
      { method: "POST" },
    ),
  runResult: (run: TranscriptionRun, provider: ProviderKey) =>
    request<ProviderResult>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${run.job_id}/runs/${run.id}/results/${provider}`,
    ),
  compareRun: (run: ReviewContext, glossary: string[] = []) =>
    request<ComparisonReport>(
      `/api/v1/projects/${encodeURIComponent(run.project_id)}/jobs/${run.job_id}/runs/${run.run_id}/comparison`,
      {
        method: "POST",
        body: body({ glossary }),
      },
    ),
  evaluate: (reference: string, hypothesis: string) =>
    request<EvaluationResult>("/api/v1/evaluation", {
      method: "POST",
      body: body({ reference, hypothesis }),
    }),
  jobs: (project: string, archived = false) =>
    request<{ items: AudioJob[] }>(
      `/api/v1/projects/${encodeURIComponent(project)}/jobs?archived=${archived}`,
    ),
  uploadJob: (project: string, jobId: string, signal?: AbortSignal) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(project)}/jobs/${jobId}`,
      { signal },
    ),
  uploadLimits: (project: string) =>
    request<{ max_bytes: number; max_seconds: number; storage?: "server_private_disk" | "gcs_private"; asr_enabled?: boolean }>(
      `/api/v1/projects/${encodeURIComponent(project)}/jobs/limits`,
    ),
  createUpload: (
    project: string,
    data: {
      request_id: string;
      file_name: string;
      size_bytes: number;
      sha256: string;
      consent: "authorized_non_student";
      participant_count?: number | null;
    },
    signal?: AbortSignal,
  ) =>
    request<AudioJob>(`/api/v1/projects/${encodeURIComponent(project)}/jobs`, {
      method: "POST",
      body: body(data),
      signal,
    }),
  uploadChunk: (
    job: AudioJob,
    offset: number,
    data: Blob,
    signal: AbortSignal,
  ) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/audio?offset=${offset}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        body: data,
        signal,
      },
    ),
  createUploadSession: (job: AudioJob, origin: string, signal?: AbortSignal) =>
    request<{ url: string | null; chunk_bytes: number; uploaded_bytes: number }>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/upload-session`,
      { method: "POST", body: body({ origin }), signal },
    ),
  uploadGcsChunk: async (
    url: string,
    data: Blob,
    offset: number,
    total: number,
    signal: AbortSignal,
  ) => {
    const response = await fetch(url, {
      method: "PUT",
      headers: {
        "Content-Type": "application/octet-stream",
        "Content-Range": `bytes ${offset}-${offset + data.size - 1}/${total}`,
      },
      body: data,
      signal,
      credentials: "omit",
      redirect: "error",
    });
    if (response.status !== 200 && response.status !== 201 && response.status !== 308)
      throw new Error("GCS 업로드가 중단됐습니다. 파일을 다시 선택해 재시도하세요.");
    return offset + data.size;
  },
  completeUpload: (job: AudioJob, signal?: AbortSignal) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/complete`,
      { method: "POST", signal },
    ),
  cancelUpload: (job: AudioJob) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/cancel`,
      { method: "POST" },
    ),
  archiveUploadJob: (job: AudioJob) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/archive`,
      { method: "POST", body: body({ revision: job.revision }) },
    ),
  restoreUploadJob: (job: AudioJob) =>
    request<AudioJob>(
      `/api/v1/projects/${encodeURIComponent(job.project_id)}/jobs/${job.id}/restore`,
      { method: "POST", body: body({ revision: job.revision }) },
    ),
  health: () =>
    request<{ status: string; mode: string; auth_mode: AuthMode }>("/health"),
  me: () => request<AppUser>("/api/v1/me"),
  projects: (archived = false, offset = 0) =>
    request<{ items: Project[]; total: number }>(
      `/api/v1/projects?limit=100&offset=${offset}&archived=${archived}`,
    ),
  project: (id: string) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(id)}`),
  createProject: (title: string, description: string) =>
    request<Project>("/api/v1/projects", {
      method: "POST",
      body: body({ title, description }),
    }),
  updateProject: (p: Project, title: string, description: string) =>
    request<Project>(`/api/v1/projects/${p.id}`, {
      method: "PATCH",
      body: body({ title, description, revision: p.revision }),
    }),
  archiveProject: (p: Project) =>
    request<Project>(`/api/v1/projects/${p.id}`, {
      method: "DELETE",
      body: body({ revision: p.revision }),
    }),
  restoreProject: (p: Project) =>
    request<Project>(`/api/v1/projects/${p.id}/restore`, {
      method: "POST",
      body: body({ revision: p.revision }),
    }),
  members: (p: Project) =>
    request<{ items: Member[] }>(`/api/v1/projects/${p.id}/members`),
  invite: (p: Project, email: string) =>
    request<Project>(`/api/v1/projects/${p.id}/collaborators`, {
      method: "POST",
      body: body({ email, revision: p.revision }),
    }),
  removeMember: (p: Project, uid: string) =>
    request<Project>(
      `/api/v1/projects/${p.id}/collaborators/${encodeURIComponent(uid)}`,
      { method: "DELETE", body: body({ revision: p.revision }) },
    ),
  users: (offset = 0) =>
    request<{ items: AppUser[]; next_offset: number | null }>(
      `/api/v1/admin/users?limit=20&offset=${offset}`,
    ),
  approve: (uid: string, role: "researcher" | "collaborator" | "pending") =>
    request<AppUser>(`/api/v1/admin/users/${encodeURIComponent(uid)}`, {
      method: "PATCH",
      body: body({ role }),
    }),
  transcript: () => request<Transcript>("/api/v1/transcripts/demo"),
  system: () => request<System>("/api/v1/system"),
  save: (id: string, draft: SegmentDraft) =>
    request<Segment>(
      `/api/v1/transcripts/demo/segments/${encodeURIComponent(id)}`,
      { method: "PATCH", body: body(draft) },
    ),
  async download(format: "txt" | "csv" | "json") {
    return downloadFile(
      `/api/v1/exports/demo?format=${format}`,
      `sciencetalk-mock.${format}`,
    );
  },
};
