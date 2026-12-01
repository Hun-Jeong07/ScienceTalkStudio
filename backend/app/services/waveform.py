"""Authenticated, local-only overview peaks; never writes Firestore or calls ASR."""
import hashlib
import json
import math
import subprocess
import sys
import tempfile
import threading
from array import array

from fastapi import HTTPException

from app.services.audio_storage import file_lock

RATE = 8000
POINTS = 1200
MAX_SECONDS = 7200
MAX_PCM = (MAX_SECONDS + 1) * RATE * 2
_generation = threading.BoundedSemaphore(1)


def _valid(data, job):
    return (isinstance(data, dict) and data.get("version") == 1
            and data.get("source_sha256") == job["sha256"]
            and isinstance(data.get("duration_seconds"), (int, float))
            and math.isfinite(data["duration_seconds"]) and data["duration_seconds"] > 0
            and abs(data["duration_seconds"] - job["audio"]["duration_seconds"]) < 1
            and isinstance(data.get("peaks"), list) and 1 <= len(data["peaks"]) <= POINTS
            and all(type(p) in (int, float) and math.isfinite(p) and 0 <= p <= 1 for p in data["peaks"]))


def waveform(service, job):
    folder = service.storage.folder(job["id"])
    source, cache = folder / "original.audio", folder / "waveform-v1.json"
    if job["status"] != "READY" or not source.is_file():
        raise HTTPException(404, "이 서버에서 원본 음성을 찾을 수 없습니다.")
    duration = job["audio"]["duration_seconds"]
    if not 0 < duration <= MAX_SECONDS:
        raise HTTPException(422, "파형은 최대 120분 음성까지 지원합니다.")
    # Caller checks current project membership before even reading the cache.
    with service.storage.lock(job["id"]):
        try:
            if cache.stat().st_size < 40000:
                data = json.loads(cache.read_text(encoding="utf-8"))
                if _valid(data, job):
                    return data
        except (OSError, ValueError):
            pass
        if not _generation.acquire(blocking=False):
            raise HTTPException(429, "다른 음성의 파형을 만드는 중입니다. 잠시 후 다시 시도하세요.")
        try:
            with source.open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            if source.stat().st_size != job["size_bytes"] or digest != job["sha256"]:
                raise HTTPException(409, "원본 음성의 크기 또는 해시가 다릅니다.")
            # Temporary PCM is disk-backed and capped; no full decoded buffer in browser/RAM.
            with file_lock(service.storage.root / ".space.lock"):
                service.storage.check_space(MAX_PCM + 40000)
                with tempfile.TemporaryFile(dir=folder, suffix=".waveform.pcm") as pcm:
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
                        raise ValueError("invalid PCM duration/size")
                    samples, peaks = size // 2, []
                    count = min(POINTS, samples)
                    pcm.seek(0)
                    for i in range(count):
                        block = array("h")
                        block.frombytes(pcm.read(((i + 1) * samples // count - i * samples // count) * 2))
                        if sys.byteorder != "little":
                            block.byteswap()
                        peaks.append(round(max(abs(min(block)), abs(max(block))) / 32768, 4))
            data = {"version": 1, "source_sha256": digest, "duration_seconds": samples / RATE, "peaks": peaks}
            temporary = cache.with_suffix(".tmp")
            try:
                temporary.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
                temporary.replace(cache)
            finally:
                temporary.unlink(missing_ok=True)
            return data
        except subprocess.TimeoutExpired:
            raise HTTPException(504, "파형 준비 시간이 초과됐습니다. 잠시 후 파형 다시 불러오기를 실행하세요. 원본 재생은 사용할 수 있습니다.", headers={"Retry-After": "2"}) from None
        except (OSError, subprocess.SubprocessError, ValueError):
            raise HTTPException(422, "파형을 만들지 못했습니다. 원본 음성 재생은 사용할 수 있습니다.") from None
        finally:
            _generation.release()
