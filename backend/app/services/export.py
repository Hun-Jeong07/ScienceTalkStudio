import csv
import io
import json


def safe_cell(value: str) -> str:
    # CSV를 Excel로 열 때 전사 텍스트가 수식으로 실행되지 않도록 한다.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else value


def export_transcript(transcript, format: str) -> tuple[str, str]:
    mode = transcript.get("mode", "mock")
    recorded = mode == "live" or bool(transcript.get("run_id") and transcript.get("source"))
    snapshot = transcript.get('snapshot')
    def seconds(value):
        return "" if value is None else value / 1000

    def stamp(value):
        return "시간 미상" if value is None else f"{value/1000:.1f}"
    if format == "json":
        return json.dumps(transcript, ensure_ascii=False, indent=2), "application/json"
    if format == "txt":
        lines = ["[MOCK · 합성 전사문 · 실제 음성 인식 결과 아님]" if mode == "mock" else "[LIVE · Cloudflare 전사 · 연구자 확인 별도]", *([transcript["title"]] if recorded else [])]
        if snapshot:
            lines[:1] = [f"[{'MOCK · 합성 전사문 · ' if mode == 'mock' else ''}검토 완료 보존본 · 읽기 전용 · {snapshot['id']} · {snapshot['captured_at']}]"]
        lines += [f"[{stamp(s['start_ms'])}–{stamp(s['end_ms'])}] {s['speaker']}: {s['text']}" + (f" [{s['status']}]" if recorded else "") + (f" [검토 우선순위 {s.get('priority', 'low')} {s.get('priority_score', 0)}]" if recorded else "") + (" [직접 추가 포함]" if s.get("manually_added") else "") for s in transcript["segments"]]
        return "\n".join(lines), "text/plain"
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    extra = ["segment_id", "revision", "original_transcript", "timestamp_source", "run_id", "original_start_time", "original_end_time", "original_timestamp_source", "source_segment_ids", "parent_ids", "review_priority", "review_priority_score", "review_reasons", "transcript_review_status", "speaker_review_status", "boundary_review_status", "researcher_review_status"] if recorded else []
    writer.writerow(["start_time", "end_time", "speaker", "speaker_id", "transcript", "verification_status", "reviewed_by", "mode", *extra, *(["manually_added"] if recorded else []), *(['snapshot_id','captured_at','export_scope'] if snapshot else [])])
    for s in transcript["segments"]:
        dimensions = s.get("review_dimensions", {})
        values = [safe_cell(s["id"]), s["revision"], safe_cell(s["original_text"]), s.get("timestamp_source", "unknown"), transcript["id"], seconds(s.get("original_start_ms", s["start_ms"])), seconds(s.get("original_end_ms", s["end_ms"])), s.get("original_timestamp_source", s.get("timestamp_source", "unknown")), json.dumps(s.get("source_segment_ids", [s["id"]]), ensure_ascii=False), json.dumps(s.get("parent_ids", []), ensure_ascii=False), s.get("priority", "low"), s.get("priority_score", 0), json.dumps(s.get("priority_reason_labels", s.get("priority_reasons", [])), ensure_ascii=False), dimensions.get("transcript", "UNCERTAIN"), dimensions.get("speaker", "CANDIDATE"), dimensions.get("boundary", "MISSING"), dimensions.get("researcher", "UNCONFIRMED")] if recorded else []
        writer.writerow([seconds(s["start_ms"]), seconds(s["end_ms"]), safe_cell(s["speaker"]), safe_cell(s.get("speaker_id") or ""), safe_cell(s["text"]), s["status"], safe_cell(s["reviewed_by"] or ""), mode, *values, *([s.get("manually_added", False)] if recorded else []), *([snapshot['id'],snapshot['captured_at'],transcript['export_scope']] if snapshot else [])])
    return "\ufeff" + stream.getvalue(), "text/csv"
