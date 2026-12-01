import type { OperationalRow } from "../types/operations";

export function creationMonth(value: string | null) {
  if (!value) return null;
  const date = new Date(value);
  return Number.isFinite(date.getTime())
    ? date.toISOString().slice(0, 7)
    : null;
}
export const metadataKey = (row: OperationalRow) =>
  `${row.project_id}/${row.job_id}/${row.run_id || ""}`;
const known = (value: number | null | undefined) =>
  typeof value === "number" && Number.isFinite(value) && value >= 0;

export function operationsSummary(
  jobs: OperationalRow[],
  runs: OperationalRow[],
  month: string,
) {
  const selectedJobs = jobs.filter(
    (row) => creationMonth(row.created_at) === month,
  );
  const selectedRuns = runs.filter(
    (row) => creationMonth(row.created_at) === month,
  );
  const owners = new Map<
    string,
    {
      uid: string;
      jobs: number;
      live_runs: number;
      mock_runs: number;
      calls: number;
      unknown_calls: number;
      bytes: number;
      seconds: number;
      unknown_duration: number;
    }
  >();
  const owner = (uid: string | null) => {
    const key = uid || "미상";
    if (!owners.has(key))
      owners.set(key, {
        uid: key,
        jobs: 0,
        live_runs: 0,
        mock_runs: 0,
        calls: 0,
        unknown_calls: 0,
        bytes: 0,
        seconds: 0,
        unknown_duration: 0,
      });
    return owners.get(key)!;
  };
  const jobStatuses: Record<string, number> = {},
    runStatuses: Record<string, number> = {};
  for (const job of selectedJobs) {
    const row = owner(job.owner_uid);
    row.jobs++;
    if (known(job.size_bytes)) row.bytes += job.size_bytes!;
    if (known(job.duration_seconds)) row.seconds += job.duration_seconds!;
    else row.unknown_duration++;
    jobStatuses[job.status] = (jobStatuses[job.status] || 0) + 1;
  }
  for (const run of selectedRuns) {
    const row = owner(run.owner_uid);
    if (run.mode === "live") {
      row.live_runs++;
      if (known(run.external_asr_calls)) row.calls += run.external_asr_calls!;
      else row.unknown_calls++;
    } else if (run.mode === "mock") row.mock_runs++;
    runStatuses[run.status] = (runStatuses[run.status] || 0) + 1;
  }
  return {
    owners: [...owners.values()].sort((a, b) => a.uid.localeCompare(b.uid)),
    jobStatuses,
    runStatuses,
    jobs: selectedJobs,
    runs: selectedRuns,
    unknown_creation_date:
      jobs.filter((r) => !creationMonth(r.created_at)).length +
      runs.filter((r) => !creationMonth(r.created_at)).length,
    unknown_sizes: selectedJobs.filter((r) => !known(r.size_bytes)).length,
    unknown_durations: selectedJobs.filter((r) => !known(r.duration_seconds))
      .length,
    unknown_modes: selectedRuns.filter(
      (r) => r.mode !== "live" && r.mode !== "mock",
    ).length,
    metadata_issues: [...jobs, ...runs].filter((r) => r.invalid_fields?.length)
      .length,
  };
}
