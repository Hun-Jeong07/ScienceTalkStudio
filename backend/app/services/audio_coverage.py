"""Local RMS sound intervals compared with saved transcript times; not speech recognition/VAD."""
from array import array
import hashlib
import json
import math
import subprocess
import sys
import tempfile
import threading
import time

from fastapi import HTTPException

from app.services.audio_storage import file_lock
from app.services.waveform import MAX_PCM, MAX_SECONDS, RATE

WINDOW_MS = 20
SILENCE_MS = 400
MIN_GAP_MS = 300
MAX_INTERVALS = 20000
_generation = threading.BoundedSemaphore(1)


def sound_intervals(pcm, threshold_db):
    threshold_squared = (32768 * 10 ** (threshold_db / 20)) ** 2
    intervals, start, end, samples = [], None, 0, 0
    deadline = time.monotonic() + 30
    while block := pcm.read(RATE * WINDOW_MS // 1000 * 2):
        values = array("h"); values.frombytes(block)
        if sys.byteorder != "little": values.byteswap()
        frame_start = samples * 1000 // RATE
        samples += len(values)
        frame_end = samples * 1000 // RATE
        if sum(v * v for v in values) / len(values) > threshold_squared:
            if start is None:
                start = frame_start
            elif frame_start - end >= SILENCE_MS:
                intervals.append([start, end]); start = frame_start
            end = frame_end
        if len(intervals) > MAX_INTERVALS or time.monotonic() > deadline:
            raise ValueError("analysis limit")
    if start is not None: intervals.append([start, end])
    return intervals, samples * 1000 // RATE


def valid_cache(data, job, threshold):
    if (not isinstance(data, dict) or data.get("version") != 1 or data.get("threshold_db") != threshold
            or data.get("source_sha256") != job["sha256"] or type(data.get("duration_ms")) is not int
            or not 0 < data["duration_ms"] <= MAX_SECONDS * 1000
            or abs(data["duration_ms"] - job["audio"]["duration_seconds"] * 1000) >= 1000
            or not isinstance(data.get("intervals"), list) or len(data["intervals"]) > MAX_INTERVALS):
        return False
    previous = -1
    for interval in data["intervals"]:
        if (not isinstance(interval, list) or len(interval) != 2 or any(type(n) is not int for n in interval)
                or not 0 <= interval[0] < interval[1] <= data["duration_ms"] or interval[0] < previous):
            return False
        previous = interval[1]
    return True


def analyze_sound(service, job, threshold):
    folder = service.storage.folder(job["id"])
    source, cache = folder / "original.audio", folder / f"sound-v1-{abs(threshold)}.json"
    duration = job["audio"]["duration_seconds"]
    if job["status"] != "READY" or not source.is_file():
        raise HTTPException(404, "이 서버에서 원본 음성을 찾을 수 없습니다.")
    if not math.isfinite(duration) or not 0 < duration <= MAX_SECONDS:
        raise HTTPException(422, "음성 공백 확인은 최대 120분까지 지원합니다.")
    with service.storage.lock(job["id"]):
        try:
            with source.open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            if source.stat().st_size != job["size_bytes"] or digest != job["sha256"]:
                raise HTTPException(409, "원본 음성의 크기 또는 해시가 다릅니다.")
            try:
                if cache.stat().st_size < 800000:
                    data = json.loads(cache.read_text(encoding="utf-8"))
                    if valid_cache(data, job, threshold): return data
            except (OSError, ValueError):
                pass
            if not _generation.acquire(blocking=False):
                raise HTTPException(429, "다른 음성을 분석 중입니다. 잠시 후 다시 시도하세요.")
            try:
                with file_lock(service.storage.root / ".space.lock"):
                    service.storage.check_space(MAX_PCM + 800000)
                    with tempfile.TemporaryFile(dir=folder, suffix=".coverage.pcm") as pcm:
                        subprocess.run([
                            service.settings.ffmpeg_path, "-nostdin", "-v", "error", "-threads", "1",
                            "-protocol_whitelist", "file", "-format_whitelist", "mp3,wav", "-i", str(source),
                            "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE),
                            "-t", str(duration + 0.5), "-fs", str(MAX_PCM),
                            "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
                        ], stdout=pcm, stderr=subprocess.DEVNULL, timeout=45, check=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                        size = pcm.tell()
                        if not 0 < size < MAX_PCM or size % 2 or abs(size / (RATE * 2) - duration) >= 1:
                            raise ValueError("PCM duration/size")
                        pcm.seek(0)
                        intervals, duration_ms = sound_intervals(pcm, threshold)
                data = {"version": 1, "source_sha256": digest, "threshold_db": threshold,
                        "duration_ms": duration_ms, "intervals": intervals}
                if not valid_cache(data, job, threshold): raise ValueError("analysis result")
                temporary = cache.with_suffix(".tmp")
                try:
                    temporary.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
                    temporary.replace(cache)
                finally:
                    temporary.unlink(missing_ok=True)
                return data
            finally:
                _generation.release()
        except subprocess.TimeoutExpired:
            raise HTTPException(504, "음성 분석 시간이 초과됐습니다. 잠시 후 다시 분석하세요. 원본 재생은 사용할 수 있습니다.", headers={"Retry-After": "2"}) from None
        except (OSError, subprocess.SubprocessError, ValueError):
            raise HTTPException(422, "음성을 분석하지 못했습니다. 원본 재생은 사용할 수 있습니다.") from None


def uncovered(intervals, segments, duration):
    times, unknown, empty = [], 0, 0
    for segment in segments:
        if not segment["text"].strip():
            empty += 1
            continue
        a, b = segment["start_ms"], segment["end_ms"]
        if a is None or b is None or a >= duration or b <= a:
            unknown += 1
            continue
        times.append([max(0, a), min(duration, b)])
    merged = []
    for a, b in sorted(times):
        if merged and a <= merged[-1][1]: merged[-1][1] = max(b, merged[-1][1])
        else: merged.append([a, b])
    gaps, index = [], 0
    for start, end in intervals:
        start, end = max(0, start), min(duration, end)
        cursor = start
        while index < len(merged) and merged[index][1] <= start: index += 1
        scan = index
        while scan < len(merged) and merged[scan][0] < end:
            a, b = merged[scan]
            if a - cursor >= MIN_GAP_MS: gaps.append({"start_ms": cursor, "end_ms": a})
            cursor = max(cursor, b)
            scan += 1
        if end - cursor >= MIN_GAP_MS: gaps.append({"start_ms": cursor, "end_ms": end})
    return gaps, unknown, empty


def coverage(review, project_id, job_id, run_id, user, threshold, method='rms', vad_mode=1):
    # Access, canonical ASR hash and all saved references are checked before the audio/cache is read.
    transcript = review.get(project_id, job_id, run_id, user)
    job = review.jobs.repo.get(project_id, job_id)
    if method == 'webrtc_vad':
        from app.services.speech_activity import analyze_speech
        data = analyze_speech(review.jobs, job, vad_mode)
    else: data = analyze_sound(review.jobs, job, threshold)
    duration = min(data["duration_ms"], int(transcript["audio"]["duration_seconds"] * 1000))
    gaps, unknown, empty = uncovered(data["intervals"], transcript["segments"], duration)
    result = {"version": 1, "method": "rms_sound_intervals" if method == 'rms' else 'webrtc_vad', "source_sha256": data["source_sha256"],
            "result_sha256": transcript["source"]["result_sha256"], "threshold_db": threshold,
            "window_ms": WINDOW_MS, "minimum_silence_ms": SILENCE_MS, "minimum_gap_ms": MIN_GAP_MS,
            "duration_ms": duration, "structure_revision": transcript["structure_revision"],
            "segment_revisions": {s["id"]: s["revision"] for s in transcript["segments"]},
            "sound_interval_count": len(data["intervals"]), "unknown_time_count": unknown, "empty_text_count": empty,
            "candidate_count": len(gaps), "candidate_duration_ms": sum(g["end_ms"] - g["start_ms"] for g in gaps),
            "candidates": gaps[:200], "truncated": len(gaps) > 200}
    if method == 'webrtc_vad':
        from app.services.speech_activity import public_report
        result.update(threshold_db=None, window_ms=data['engine']['frame_ms'], minimum_silence_ms=data['engine']['minimum_silence_ms'],
                      sound_interval_count=0, **public_report(data,duration))
    return result
