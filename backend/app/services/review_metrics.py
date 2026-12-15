"""Human review counts and timeline unions, independent of ASR agreement."""
import math


def timeline(intervals):
    events = {}
    for start, end in intervals:
        events[start] = events.get(start, 0) + 1
        events[end] = events.get(end, 0) - 1
    covered = overlap = active = 0
    previous = 0
    for point, change in sorted(events.items()):
        if active: covered += point - previous
        if active > 1: overlap += point - previous
        active += change
        previous = point
    return covered, overlap


def review_metrics(segments, duration_seconds=None):
    duration = (int(duration_seconds * 1000) if type(duration_seconds) in {int, float}
                and math.isfinite(duration_seconds) and duration_seconds > 0 else None)
    if duration == 0: duration = None
    statuses = {status: sum(s["status"] == status for s in segments)
                for status in ("REVIEWED", "NEEDS_REVIEW", "UNRESOLVED")}
    intervals, reviewed = [], []
    unknown = coarse = 0
    for segment in segments:
        if not segment["text"].strip(): continue
        start, end = segment["start_ms"], segment["end_ms"]
        if (type(start) is not int or type(end) is not int or not 0 <= start < end
                or (duration is not None and end > duration)):
            unknown += 1
            continue
        intervals.append((start, end))
        if segment["status"] == "REVIEWED": reviewed.append((start, end))
        if segment.get("timestamp_source") == "chunk": coarse += 1
    covered, overlap = timeline(intervals)
    reviewed_ms, _ = timeline(reviewed)
    priorities = {level: sum(s.get("priority") == level for s in segments) for level in ("high", "normal", "low")}
    reviewed_by_priority = {level: sum(s.get("priority") == level and s.get("status") == "REVIEWED" for s in segments) for level in ("high", "normal", "low")}
    return {"scope": "active_saved_segments", "segment_count": len(segments), "statuses": statuses,
            "reviewed_fraction": round(statuses["REVIEWED"] / len(segments), 8) if segments else None,
            "empty_text_count": sum(not s["text"].strip() for s in segments),
            "text_changed_count": sum(s["text"] != s["original_text"] for s in segments),
            "reviewed_segment_count": statuses["REVIEWED"],
            "speaker_confirmed_count": sum(s.get("review_dimensions", {}).get("speaker") == "CONFIRMED" for s in segments),
            "priority_counts": priorities,
            "reviewed_by_priority": reviewed_by_priority,
            "manually_added_count": sum(bool(s.get("manually_added")) for s in segments),
            "time": {"denominator": "full_recording_ms", "recording_ms": duration,
                     "timed_nonempty_count": len(intervals), "unknown_or_invalid_time_count": unknown,
                     "coarse_timed_count": coarse, "transcript_covered_ms": covered, "overlap_ms": overlap,
                     "reviewed_covered_ms": reviewed_ms,
                     "reviewed_coverage_fraction": round(reviewed_ms / duration, 8) if duration else None}}
