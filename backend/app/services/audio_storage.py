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
