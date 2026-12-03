import type { ReviewContext } from "../types";
import type { TimingSession } from "../types/study-timing";
export function timingJSON(
  context: ReviewContext,
  items: TimingSession[],
  more: boolean,
) {
  return JSON.stringify(
    {
      version: 1,
      scope: "records_loaded_in_this_view",
      context,
      has_more_records: more,
      measurement: "manual_server_confirmed_intervals",
      maximum_gap_seconds: 90,
      limitations: [
        "manual timing is not an attention detector",
        "long unconfirmed gaps are excluded",
        "short idle periods may be included",
        "conditions and source results must be matched before efficacy comparisons",
        "not total preprocessing pipeline duration",
      ],
      items,
    },
    null,
    2,
  );
}
export function timingCSV(items: TimingSession[], more = false) {
  const cell = (value: unknown) => {
    let text = String(value ?? "");
    if (/^[\s]*[=+\-@]|^[\t\r]/.test(text)) text = "'" + text;
    return '"' + text.replace(/"/g, '""') + '"';
  };
  const columns = [
    "session_id",
    "condition",
    "state",
    "confirmed_seconds",
    "excluded_gap_seconds",
    "interruptions",
    "owner_uid",
    "owner_name",
    "mode",
    "source_sha256",
    "result_hashes",
    "run_id",
    "revision",
    "started_at",
    "updated_at",
    "finished_at",
    "last_reason",
    "export_scope",
    "has_more_records",
  ];
  return (
    "\ufeff" +
    [
      columns,
      ...items.map((s) => [
        s.id,
        s.condition,
        s.state,
        s.active_ms / 1000,
        s.excluded_gap_ms / 1000,
        s.interruption_count,
        s.owner_uid,
        s.owner_name,
        s.reference.mode,
        s.reference.source_sha256,
        JSON.stringify(s.reference.result_hashes),
        s.run_id,
        s.revision,
        s.started_at,
        s.updated_at,
        s.finished_at,
        s.last_reason,
        "records_loaded_in_this_view",
        more,
      ]),
    ]
      .map((row) => row.map(cell).join(","))
      .join("\r\n")
  );
}
