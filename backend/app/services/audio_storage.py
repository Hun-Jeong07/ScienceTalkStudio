import hashlib
import json
import logging
import math
import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException

CHUNK_BYTES = 4 * 1024 * 1024
AUDIO_RANGE_MAX_BYTES = CHUNK_BYTES
STREAM_CHUNK_BYTES = 1024 * 1024
logger = logging.getLogger(__name__)


class OriginalAudioStreamFailure(RuntimeError):
    def __init__(self, stage, exception_type, http_status):
        super().__init__("원본 음성 스트림을 읽지 못했습니다.")
        self.stage = stage
        self.exception_type = exception_type
        self.http_status = http_status


def log_original_audio_failure(stage, exception_type, http_status, response_started):
    logger.error(
        "original_audio_failure stage=%s exception_type=%s http_status=%s response_started=%s",
        stage,
        exception_type,
        http_status,
        str(response_started).lower(),
    )


def parse_audio_range(value, total_size):
    if type(total_size) is not int or total_size <= 0:
        raise HTTPException(404, "원본 음성을 찾을 수 없습니다.")
    if value is None:
        if total_size > AUDIO_RANGE_MAX_BYTES:
            raise HTTPException(
                400,
                "대용량 원본 음성은 Range 요청이 필요합니다.",
                headers={"Accept-Ranges": "bytes"},
            )
        return 0, total_size - 1, 200
    try:
        unit, interval = value.strip().split("=", 1)
        if unit.strip().lower() != "bytes" or "," in interval:
            raise ValueError()
        first, last = interval.strip().split("-", 1)
        if not first:
            if not last.isascii() or not last.isdigit():
                raise ValueError()
            suffix = int(last)
            if suffix <= 0:
                raise ValueError()
            length = min(suffix, total_size, AUDIO_RANGE_MAX_BYTES)
            start = total_size - length
            end = total_size - 1
        else:
            if not first.isascii() or not first.isdigit():
                raise ValueError()
            if last and (not last.isascii() or not last.isdigit()):
                raise ValueError()
            start = int(first)
            if start >= total_size:
                raise ValueError()
            requested_end = int(last) if last else total_size - 1
            if requested_end < start:
                raise ValueError()
            end = min(
                requested_end,
                start + AUDIO_RANGE_MAX_BYTES - 1,
                total_size - 1,
            )
        return start, end, 206
    except (ValueError, TypeError):
        raise HTTPException(
            416,
            "지원하지 않는 음성 범위입니다.",
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes */{total_size}",
            },
        ) from None


def stream_audio_reader(
    source,
    start,
    end,
    chunk_size=STREAM_CHUNK_BYTES,
    response_status=200,
    is_retryable=None,
):
    remaining = end - start + 1
    if remaining <= 0:
        source.close()
        raise ValueError("Invalid audio range")

    def close_source(response_started, http_status):
        try:
            source.close()
        except Exception as error:
            log_original_audio_failure(
                "stream_close", type(error).__name__, http_status, response_started
            )

    def fail(stage, error, response_started, http_status):
        close_source(response_started, http_status)
        status = 503 if is_retryable and is_retryable(error) else 500
        raise OriginalAudioStreamFailure(
            stage, type(error).__name__, status if not response_started else http_status
        ) from None

    try:
        source.seek(start)
    except Exception as error:
        fail("stream_open", error, False, 500)
    try:
        first = source.read(min(chunk_size, remaining))
    except Exception as error:
        fail("stream_read", error, False, 500)
    if not first:
        close_source(False, 500)
        raise OriginalAudioStreamFailure("stream_read", "UnexpectedEOF", 500)
    if len(first) > remaining:
        first = first[:remaining]

    def chunks():
        left = remaining - len(first)
        failed = False
        try:
            yield first
            while left > 0:
                try:
                    data = source.read(min(chunk_size, left))
                except Exception as error:
                    log_original_audio_failure(
                        "stream_read", type(error).__name__, response_status, True
                    )
                    failed = True
                    raise OriginalAudioStreamFailure(
                        "stream_read", type(error).__name__, response_status
                    ) from None
                if not data:
                    log_original_audio_failure(
                        "stream_read", "UnexpectedEOF", response_status, True
                    )
                    failed = True
                    raise OriginalAudioStreamFailure(
                        "stream_read", "UnexpectedEOF", response_status
                    )
                if len(data) > left:
                    data = data[:left]
                left -= len(data)
                yield data
        except OriginalAudioStreamFailure:
            failed = True
            raise
        finally:
            try:
                source.close()
            except Exception as error:
                log_original_audio_failure(
                    "stream_close", type(error).__name__, response_status, True
                )
                if not failed:
                    raise OriginalAudioStreamFailure(
                        "stream_close", type(error).__name__, response_status
                    ) from None

    return chunks()


@contextmanager
def file_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise HTTPException(409, "다른 업로드 작업이 진행 중입니다. 잠시 후 다시 시도하세요.") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


class AudioStorage:
    kind = "local"

    def __init__(self, settings):
        self.settings = settings
        self._validated_originals = {}
        namespace = settings.auth_mode + "-" + (settings.firebase_project_id or "local")
        # 프로젝트 ID는 경로가 아니라 해시로만 사용한다.
        namespace = hashlib.sha256(namespace.encode()).hexdigest()[:20]
        self.root = (settings.local_data_dir / "private-audio" / namespace).resolve()
        if os.name == "nt" and not str(self.root).startswith("\\\\?\\"):
            self.root = Path("\\\\?\\" + str(self.root))
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def folder(self, job_id):
        try:
            name = str(UUID(job_id))
        except ValueError:
            raise HTTPException(404, "작업을 찾을 수 없습니다.") from None
        folder = self.root / name
        folder.mkdir(exist_ok=True, mode=0o700)
        return folder

    def lock(self, job_id):
        return file_lock(self.folder(job_id) / ".lock")

    def used_bytes(self):
        total = 0
        for path in self.root.rglob("*"):
            try:
                if path.is_file():
                    total += path.stat().st_size
            except FileNotFoundError:
                # 다른 작업의 취소/만료 청소와 겹친 파일은 이미 공간을 반환했다.
                continue
        return total

    def check_space(self, extra):
        if self.used_bytes() + extra > self.settings.upload_disk_limit_bytes:
            raise HTTPException(507, "서버의 음성 저장 한도에 도달했습니다.")
        if shutil.disk_usage(self.root).free < extra + 64 * 1024 * 1024:
            raise HTTPException(507, "서버의 디스크 여유 공간이 부족합니다.")

    def chunks(self, job_id):
        return sorted(self.folder(job_id).glob("*.chunk"), key=lambda p: int(p.stem))

    def offset(self, job_id):
        total = 0
        for part in self.chunks(job_id):
            if int(part.stem) != total:
                raise HTTPException(409, "업로드 조각을 확인할 수 없습니다.")
            total += part.stat().st_size
        return total

    async def receive(self, request, job, offset):
        folder = self.folder(job["id"])
        current = self.offset(job["id"])
        if offset > current:
            raise HTTPException(409, "업로드 위치가 다릅니다. 상태를 새로고침하세요.")
        if offset % CHUNK_BYTES != 0:
            raise HTTPException(409, "잘못된 업로드 위치입니다.")
        expected = min(CHUNK_BYTES, job["size_bytes"] - offset)
        if expected <= 0:
            raise HTTPException(409, "업로드가 이미 끝났습니다.")
        temporary = folder / (uuid4().hex + ".part")
        try:
            with file_lock(self.root / ".space.lock"):
                self.check_space(expected)
                count = 0
                with temporary.open("xb") as output:
                    async for chunk in request.stream():
                        count += len(chunk)
                        if count > expected:
                            raise HTTPException(413, "업로드 조각 크기를 초과했습니다.")
                        output.write(chunk)
                    output.flush()
                    os.fsync(output.fileno())
                if count != expected:
                    raise HTTPException(400, "전송이 끝나지 않았습니다. 파일을 다시 선택해 이어 올리세요.")
                destination = folder / f"{offset}.chunk"
                if destination.exists():
                    with destination.open("rb") as previous, temporary.open("rb") as incoming:
                        if hashlib.file_digest(previous, "sha256").digest() != hashlib.file_digest(incoming, "sha256").digest():
                            raise HTTPException(409, "기존 조각과 다른 파일입니다.")
                else:
                    if offset != current:
                        raise HTTPException(409, "업로드 위치가 다릅니다.")
                    temporary.replace(destination)
            return self.offset(job["id"])
        finally:
            temporary.unlink(missing_ok=True)

    def queue(self, job):
        folder = self.folder(job["id"])
        temporary = folder / "queue.tmp"
        temporary.write_text(json.dumps({"project_id": job["project_id"], "id": job["id"]}), encoding="utf-8")
        temporary.replace(folder / "queue.json")

    def session(self, job):
        with self.lock(job["id"]):
            marker = self.folder(job["id"]) / "session.json"
            if not marker.exists():
                temporary = marker.with_suffix(".tmp")
                temporary.write_text(json.dumps({key: job[key] for key in ("project_id", "id", "expires_at")}), encoding="utf-8")
                temporary.replace(marker)

    def assemble(self, job):
        folder = self.folder(job["id"])
        path = folder / "original.pending"
        try:
            with file_lock(self.root / ".space.lock"):
                path.unlink(missing_ok=True)
                self.check_space(job["size_bytes"])
                digest = hashlib.sha256()
                size = 0
                with path.open("xb") as output:
                    for part in self.chunks(job["id"]):
                        with part.open("rb") as source:
                            while data := source.read(64 * 1024):
                                digest.update(data)
                                output.write(data)
                                size += len(data)
                    output.flush()
                    os.fsync(output.fileno())
                if size != job["size_bytes"] or digest.hexdigest() != job["sha256"]:
                    raise HTTPException(422, "파일 크기 또는 SHA-256이 일치하지 않습니다.")
            return path
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    def probe(self, path: Path, job):
        try:
            result = subprocess.run([
                self.settings.ffprobe_path, "-v", "error", "-max_alloc", "33554432",
                "-protocol_whitelist", "file", "-format_whitelist", "mp3,wav",
                "-max_streams", "4", "-probesize", "8388608", "-analyzeduration", "10000000",
                "-show_entries", "format=format_name,duration,bit_rate:stream=codec_type,codec_name,sample_rate,channels,bit_rate",
                "-of", "json", str(path),
            ], capture_output=True, timeout=25, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError:
            raise HTTPException(503, "서버에 FFprobe가 필요합니다. 설치 후 검증을 재시도하세요.") from None
        except (subprocess.SubprocessError, OSError):
            raise HTTPException(422, "음성 형식을 확인할 수 없거나 검증 시간이 초과됐습니다.") from None
        try:
            data = json.loads(result.stdout)
            streams = data["streams"]
            fmt = data["format"]["format_name"]
            duration = float(data["format"]["duration"])
            if len(streams) != 1 or streams[0]["codec_type"] != "audio":
                raise ValueError()
            stream = streams[0]
            rate, channels = int(stream["sample_rate"]), int(stream["channels"])
            extension = job["file_name"].rsplit(".", 1)[-1].lower()
            if fmt != extension or not math.isfinite(duration) or not 0 < duration <= self.settings.upload_max_seconds:
                raise ValueError()
            if not 8000 <= rate <= 192000 or not 1 <= channels <= 8:
                raise ValueError()
            def bitrate(value):
                if type(value) is int: return value if 1 <= value <= 1000000000 else None
                if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 10:
                    parsed = int(value)
                    return parsed if 1 <= parsed <= 1000000000 else None
                return None
            return {"format": fmt, "codec": stream["codec_name"], "duration_seconds": duration, "sample_rate": rate, "channels": channels,
                    "stream_bitrate_bps": bitrate(stream.get('bit_rate')), "container_bitrate_bps": bitrate(data['format'].get('bit_rate'))}
        except (ValueError, KeyError, TypeError):
            raise HTTPException(422, "MP3/WAV 형식·길이·채널·샘플레이트 제한을 확인하세요.") from None

    def clear_parts(self, job_id, original=False):
        folder = self.folder(job_id)
        if original:
            self._validated_originals.pop(job_id, None)
        for pattern in ("*.chunk", "*.part", "*.pending", "queue.json", "queue.tmp", "session.json", "session.tmp"):
            for path in folder.glob(pattern):
                path.unlink(missing_ok=True)
        if original:
            (folder / "original.audio").unlink(missing_ok=True)

    def has_original(self, job):
        return (self.folder(job["id"]) / "original.audio").is_file()

    def ensure_local(self, job):
        path = self.folder(job["id"]) / "original.audio"
        if not path.is_file():
            raise HTTPException(404, "이 서버에서 원본 음성을 찾을 수 없습니다.")
        return path

    def stream_original(self, job, start=0, end=None, chunk_size=STREAM_CHUNK_BYTES, response_status=200):
        path = self.ensure_local(job)
        total_size = job["size_bytes"]
        end = total_size - 1 if end is None else min(end, total_size - 1)
        source = None
        try:
            source = path.open("rb")
            before = os.fstat(source.fileno())
            fingerprint = (
                before.st_size,
                before.st_mtime_ns,
                before.st_ino,
            )
            if before.st_size != total_size:
                source.close()
                raise HTTPException(409, "원본 음성의 크기가 작업 정보와 일치하지 않습니다.")
            if self._validated_originals.get(job["id"]) != (
                fingerprint,
                job["sha256"],
            ):
                digest = hashlib.file_digest(source, "sha256").hexdigest()
                after = os.fstat(source.fileno())
                current = path.stat()
                after_fingerprint = (
                    after.st_size,
                    after.st_mtime_ns,
                    after.st_ino,
                )
                current_fingerprint = (
                    current.st_size,
                    current.st_mtime_ns,
                    current.st_ino,
                )
                if (
                    after_fingerprint != fingerprint
                    or current_fingerprint != fingerprint
                    or digest != job["sha256"]
                ):
                    source.close()
                    raise HTTPException(409, "원본 음성의 크기 또는 SHA-256이 일치하지 않습니다.")
                self._validated_originals[job["id"]] = (
                    fingerprint,
                    job["sha256"],
                )
            source.seek(0)
        except HTTPException:
            raise
        except OSError as error:
            if source is not None:
                try:
                    source.close()
                except OSError as close_error:
                    log_original_audio_failure(
                        "stream_close", type(close_error).__name__, 500, False
                    )
            raise OriginalAudioStreamFailure(
                "integrity_check", type(error).__name__, 500
            ) from None
        return stream_audio_reader(
            source,
            start,
            end,
            chunk_size=chunk_size,
            response_status=response_status,
        )

    def remove_original(self, job):
        self.clear_parts(job["id"], original=True)

    def cleanup_workspace(self, job_id):
        # Local storage is durable; only Cloud Run's GCS workspace is disposable.
        return None

    def reserve_dispatch(self, job_id, run_id, provider, piece_index):
        intent = self.folder(job_id) / "runs" / str(UUID(run_id)) / f".dispatch-{provider}-{piece_index:04d}"
        intent.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            with intent.open("xb") as output:
                output.write(b"reserved")
                output.flush()
                os.fsync(output.fileno())
        except FileExistsError:
            return False
        return True
