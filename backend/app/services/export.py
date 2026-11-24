import csv
import io
import json


def safe_cell(value: str) -> str:
    # CSV를 Excel로 열 때 전사 텍스트가 수식으로 실행되지 않도록 한다.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else value


def export_transcript(transcript, format: str) -> tuple[str, str]:
    if format == "json":
        return json.dumps(transcript, ensure_ascii=False, indent=2), "application/json"
    if format == "txt":
        lines = ["[MOCK · 합성 전사문 · 실제 음성 인식 결과 아님]"]
        lines += [f"[{s['start_ms']/1000:.1f}–{s['end_ms']/1000:.1f}] {s['speaker']}: {s['text']}" for s in transcript["segments"]]
        return "\n".join(lines), "text/plain"
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["start_time", "end_time", "speaker", "transcript", "verification_status", "reviewed_by", "mode"])
    for s in transcript["segments"]:
        writer.writerow([s["start_ms"]/1000, s["end_ms"]/1000, safe_cell(s["speaker"]), safe_cell(s["text"]), s["status"], s["reviewed_by"] or "", "mock"])
    return "\ufeff" + stream.getvalue(), "text/csv"
