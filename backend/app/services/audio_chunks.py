import subprocess
from uuid import uuid4

from fastapi import HTTPException

from app.schemas.transcription import AudioSlice
from app.services.audio_storage import file_lock


def offset_transcript(transcript, piece: AudioSlice):
    """원본 제공자 응답을 변경하지 않고 조각의 원본 시간 범위를 별도로 적용한다."""
    result = transcript.model_copy(deep=True)
    result.source_offset_ms = piece.start_ms
    result.chunk_index = piece.index
    for part in result.segments:
        part.id = f"c{piece.index}:{part.id}"
        if part.start_ms is None or part.end_ms is None:
            part.start_ms, part.end_ms, part.timestamp_source = piece.start_ms, piece.end_ms, "chunk"
        elif 0 <= part.start_ms <= part.end_ms <= piece.end_ms - piece.start_ms:
            part.start_ms += piece.start_ms
            part.end_ms += piece.start_ms
        else:
            part.start_ms = part.end_ms = None
            part.timestamp_source = "unknown"
    return result


def plan_chunks(duration_ms: int, chunk_ms=30000, overlap_ms=1000):
    if not 0 < duration_ms <= 86400000 or not 1000 <= chunk_ms <= 60000 or not 0 <= overlap_ms < chunk_ms:
        raise ValueError("잘못된 음성 분할 범위")
    slices, start = [], 0
    while start < duration_ms:
        end = min(start + chunk_ms, duration_ms)
        slices.append(AudioSlice(index=len(slices), start_ms=start, end_ms=end))
        if end == duration_ms:
            break
        start = end - overlap_ms
    return slices


def extract_chunk(storage, job, piece: AudioSlice, ffmpeg_path="ffmpeg"):
    """실제 Cloudflare용 디코딩 가능한 조각. 모의 실행은 호출하지 않는다."""
    if piece.end_ms <= piece.start_ms or piece.end_ms - piece.start_ms > 60000:
        raise ValueError("조각은 최대 60초입니다.")
    source = storage.folder(job["id"]) / "original.audio"
    output = storage.folder(job["id"]) / (uuid4().hex + ".asr.wav")
    try:
        with file_lock(storage.root / ".space.lock"):
            storage.check_space(2 * 1024 * 1024)
            subprocess.run([ffmpeg_path, "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-format_whitelist", "mp3,wav",
                            "-ss", str(piece.start_ms / 1000), "-i", str(source), "-t", str((piece.end_ms - piece.start_ms) / 1000),
                            "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", str(output)],
                           check=True, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if not 0 < output.stat().st_size <= 2 * 1024 * 1024:
                raise ValueError("조각 크기를 확인하세요.")
        return output
    except (subprocess.SubprocessError, OSError, ValueError):
        output.unlink(missing_ok=True)
        raise HTTPException(422, "음성 조각을 생성할 수 없습니다.") from None
