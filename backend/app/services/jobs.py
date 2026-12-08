import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException

from app.repositories.jobs import JobRepository
from app.schemas.jobs import UploadJob
from app.schemas.models import now
from app.security.permissions import project_access, require_creator
from app.services.audio_storage import AudioStorage


class JobService:
    def __init__(self, repo, settings, storage=None, dispatcher=None):
        self.projects = repo
        self.repo = JobRepository(repo)
        self.settings = settings
        if storage is not None:
            self.storage = storage
        elif settings.storage_backend == "gcs":
            from app.services.gcs_storage import GCSAudioStorage
            self.storage = GCSAudioStorage(settings)
        else:
            self.storage = AudioStorage(settings)
        self.dispatcher = dispatcher
        self.stopped = threading.Event()
        self.worker = None

    def access(self, project_id, user, write=False):
        project = self.projects.get_project(user.uid, project_id)
        project_access(project, user.uid, owner_only=write)
        if write:
            require_creator(user)
            if project["archived"]:
                raise HTTPException(409, "보관된 프로젝트에는 업로드할 수 없습니다.")
        return project

    def snapshot(self, job):
        if job["status"] == "UPLOADING":
            if datetime.fromisoformat(job["expires_at"]) < datetime.now(timezone.utc):
                with self.storage.lock(job["id"]):
                    job = self.repo.get(job["project_id"], job["id"])
                    if job["status"] == "UPLOADING":
                        job = self.repo.update(job, status="EXPIRED", error="업로드 세션이 만료됐습니다. 새 작업을 만드세요.")
                        if self.storage.kind == "local":
                            self.storage.clear_parts(job["id"], original=True)
                        else:
                            self.storage.remove_original(job)
            elif self.storage.kind == "local":
                # 파일 조각이 원자적으로 저장된 직후 DB 갱신 실패에도 이어 올릴 수 있다.
                job = {**job, "uploaded_bytes": self.storage.offset(job["id"])}
        return UploadJob.model_validate(job).model_dump()

    def get(self, project_id, job_id, user, write=False):
        self.access(project_id, user, write)
        return self.snapshot(self.repo.get(project_id, job_id))

    def create(self, project_id, payload, user):
        self.access(project_id, user, True)
        if payload.size_bytes > self.settings.upload_max_bytes:
            raise HTTPException(413, "파일 크기 제한을 초과했습니다.")
        job_id = str(uuid5(NAMESPACE_URL, f"{project_id}:{user.uid}:{payload.request_id}"))
        # 새 작업 요청 재전송으로 중복 작업을 만들지 않는다.
        try:
            existing = self.repo.get(project_id, job_id)
        except HTTPException as error:
            if error.status_code != 404:
                raise
        else:
            if any(existing[k] != getattr(payload, k) for k in ("file_name", "size_bytes", "sha256", "consent")):
                raise HTTPException(409, "같은 요청 ID에 다른 파일을 사용할 수 없습니다.")
            if existing.get('participant_count') != payload.participant_count:
                raise HTTPException(409, '같은 요청 ID의 참여 인원 기록이 다릅니다.')
            if existing["status"] == "UPLOADING" and self.storage.kind == "local":
                self.storage.session(existing)
            return self.snapshot(existing)
        if sum(j["status"] in {"UPLOADING", "VALIDATING"} for j in self.repo.list(project_id)) >= 5:
            raise HTTPException(409, "진행 중인 업로드를 먼저 완료하거나 취소하세요.")
        timestamp = now()
        storage_object = f"jobs/{job_id}/original.audio" if self.storage.kind == "gcs" else None
        job = UploadJob(id=job_id, project_id=project_id, owner_uid=user.uid,
                        **payload.model_dump(exclude={"request_id"}), status="UPLOADING",
                        storage="gcs_private" if self.storage.kind == "gcs" else "server_private_disk",
                        storage_object=storage_object,
                        created_at=timestamp, updated_at=timestamp,
                        expires_at=(datetime.now(timezone.utc) + timedelta(seconds=self.settings.upload_session_seconds)).isoformat()).model_dump()
        result = self.repo.create(job)
        if self.storage.kind == "local":
            self.storage.session(result)
        return self.snapshot(result)

    def upload_session(self, project_id, job_id, user, origin):
        if self.storage.kind != "gcs":
            raise HTTPException(409, "이 환경은 서버 조각 업로드를 사용합니다.")
        self.access(project_id, user, True)
        job = self.repo.get(project_id, job_id)
        if job["status"] != "UPLOADING":
            raise HTTPException(409, "업로드할 수 없는 작업 상태입니다.")
        if origin not in self.settings.allowed_origins:
            raise HTTPException(403, "허용되지 않은 업로드 출처입니다.")
        uploaded = self.storage.object_size(job)
        if uploaded == job["size_bytes"]:
            return {"url": None, "chunk_bytes": 8 * 1024 * 1024, "uploaded_bytes": uploaded}
        if uploaded:
            raise HTTPException(409, "기존 GCS 객체의 크기가 다릅니다. 업로드를 취소하고 다시 시작하세요.")
        return {"url": self.storage.create_upload_session(job, origin), "chunk_bytes": 8 * 1024 * 1024,
                "uploaded_bytes": 0}

    def finish(self, project_id, job_id, user):
        self.access(project_id, user, True)
        if self.storage.kind == "gcs":
            job = self.repo.get(project_id, job_id)
            if job["status"] == "READY":
                return job
            if job["status"] == "VALIDATING":
                self.dispatcher.enqueue_audio_validation(job)
                return job
            if job["status"] != "UPLOADING":
                raise HTTPException(409, "현재 상태에서는 업로드를 완료할 수 없습니다.")
            size = self.storage.object_size(job)
            if size != job["size_bytes"]:
                raise HTTPException(409, "GCS 파일 전송을 먼저 완료하세요.")
            job = self.repo.update(job, status="VALIDATING", uploaded_bytes=size)
            self.dispatcher.enqueue_audio_validation(job)
            return job
        with self.storage.lock(job_id):
            job = self.repo.get(project_id, job_id)
            if job["status"] == "UPLOADING" and datetime.fromisoformat(job["expires_at"]) < datetime.now(timezone.utc):
                raise HTTPException(409, "업로드 세션이 만료됐습니다.")
            job = {**job, "uploaded_bytes": self.storage.offset(job_id)} if job["status"] == "UPLOADING" else job
            if job["status"] in {"READY", "VALIDATING"}:
                return job
            if job["status"] != "UPLOADING" or job["uploaded_bytes"] != job["size_bytes"]:
                raise HTTPException(409, "파일 전송을 먼저 완료하세요.")
            # 로컬 큐 마커를 먼저 영속화한다. 중간 종료 시 작업자가 다시 수습한다.
            self.storage.queue(job)
            return self.repo.update(job, status="VALIDATING", uploaded_bytes=job["size_bytes"])

    def cancel(self, project_id, job_id, user):
        self.access(project_id, user, True)
        with self.storage.lock(job_id):
            job = self.repo.get(project_id, job_id)
            if job["status"] == "CANCELLED":
                return job
            if job["status"] != "UPLOADING":
                raise HTTPException(409, "현재 상태에서는 업로드를 취소할 수 없습니다.")
            result = self.repo.update(job, status="CANCELLED")
            if self.storage.kind == "local":
                self.storage.clear_parts(job_id, original=True)
            else:
                self.storage.remove_original(job)
            return result

    def set_archived(self, project_id, job_id, revision, user, archived):
        self.access(project_id, user, True)
        job = self.repo.get(project_id, job_id)
        if job["revision"] != revision:
            raise HTTPException(409, "작업이 변경되었습니다. 새로고침하세요.")
        if bool(job.get("archived", False)) == archived:
            return job
        if archived and job["status"] in {"UPLOADING", "VALIDATING"}:
            raise HTTPException(409, "업로드 또는 검증 중인 작업은 목록에서 숨길 수 없습니다.")
        return self.repo.update(job, archived=archived)

    def process_cloud_validation(self, project_id, job_id):
        if self.storage.kind != "gcs":
            raise HTTPException(409, "GCS 작업자가 활성화되지 않았습니다.")
        job = self.repo.get(project_id, job_id)
        if job["status"] == "READY":
            return job
        if job["status"] != "VALIDATING":
            raise HTTPException(409, "검증 대기 작업이 아닙니다.")
        try:
            original = self.storage.ensure_local(job)
            audio = self.storage.probe(original, job) if hasattr(self.storage, "probe") else AudioStorage.probe(self.storage, original, job)
            current = self.repo.get(project_id, job_id)
            if current["status"] == "READY":
                return current
            return self.repo.update(current, status="READY", audio=audio, error=None)
        except HTTPException as error:
            if error.status_code in {409, 503, 507}:
                raise
            current = self.repo.get(project_id, job_id)
            if current["status"] == "VALIDATING":
                self.repo.update(current, status="FAILED", error=error.detail)
            self.storage.remove_original(job)
            return self.repo.get(project_id, job_id)
        finally:
            self.storage.cleanup_workspace(job_id)

    def process_one(self, marker):
        payload = json.loads(marker.read_text(encoding="utf-8"))
        project_id, job_id = payload["project_id"], payload["id"]
        with self.storage.lock(job_id):
            job = self.repo.get(project_id, job_id)
            if job["status"] not in {"UPLOADING", "VALIDATING"}:
                self.storage.clear_parts(job_id, original=job["status"] != "READY")
                return
            if job["status"] == "UPLOADING":
                job = self.repo.update(job, status="VALIDATING", uploaded_bytes=job["size_bytes"])
            try:
                original = self.storage.folder(job_id) / "original.audio"
                if original.exists():
                    import hashlib
                    with original.open("rb") as stored:
                        if original.stat().st_size != job["size_bytes"] or hashlib.file_digest(stored, "sha256").hexdigest() != job["sha256"]:
                            raise HTTPException(422, "저장된 원본 해시가 일치하지 않습니다.")
                    assembled = original
                else:
                    assembled = self.storage.assemble(job)
                audio = self.storage.probe(assembled, job)
                if assembled != original:
                    assembled.replace(original)
                self.repo.update(job, status="READY", audio=audio, error=None)
                self.storage.clear_parts(job_id)
            except HTTPException as error:
                if error.status_code in {409, 503, 507}:
                    # 재시작/환경 복구 후 다시 처리할 수 있도록 큐를 남긴다.
                    if job.get("error") != error.detail:
                        self.repo.update(job, error=error.detail)
                    return
                self.repo.update(job, status="FAILED", error=error.detail)
                self.storage.clear_parts(job_id, original=True)

    def run(self):
        retry = {}
        cleanup_at = 0
        while not self.stopped.is_set():
            if time.monotonic() >= cleanup_at:
                self.expire_sessions()
                cleanup_at = time.monotonic() + 60
            for marker in list(self.storage.root.glob("*/queue.json"))[:100]:
                if self.stopped.is_set():
                    break
                due, delay = retry.get(marker, (0, 8))
                if time.monotonic() < due:
                    continue
                try:
                    self.process_one(marker)
                except HTTPException as error:
                    if error.status_code != 409:
                        logging.warning("Audio job will be retried; repository unavailable.")
                except Exception:
                    # 음성명·UID·SDK 본문 등 민감 정보는 로그에 남기지 않는다.
                    logging.warning("Audio job will be retried; processing unavailable.")
                if marker.exists():
                    delay = min(300, delay * 2)
                    retry[marker] = (time.monotonic() + delay, delay)
                else:
                    retry.pop(marker, None)
            self.stopped.wait(2)

    def expire_sessions(self):
        for marker in self.storage.root.glob("*/session.json"):
            if self.stopped.is_set():
                break
            try:
                item = json.loads(marker.read_text(encoding="utf-8"))
                if datetime.fromisoformat(item["expires_at"]) >= datetime.now(timezone.utc):
                    continue
                with self.storage.lock(item["id"]):
                    job = self.repo.get(item["project_id"], item["id"])
                    if job["status"] == "UPLOADING":
                        self.repo.update(job, status="EXPIRED", error="업로드 세션이 만료됐습니다.")
                        self.storage.clear_parts(item["id"], original=True)
                    else:
                        marker.unlink(missing_ok=True)
            except Exception:
                # 이미 처리 중이거나 저장소가 일시적으로 끊겼으면 다음 청소 주기에 재시도한다.
                continue

    def start(self):
        if self.storage.kind == "gcs":
            return
        self.worker = threading.Thread(target=self.run, name="audio-validation", daemon=True)
        self.worker.start()

    def stop(self):
        self.stopped.set()
        if self.worker:
            self.worker.join(timeout=3)
