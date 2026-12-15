"""Private GCS originals/results with a bounded Cloud Run temporary workspace."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from google.api_core.exceptions import GoogleAPICallError, NotFound, PreconditionFailed
from google.cloud import storage

from app.services.audio_storage import (
    OriginalAudioStreamFailure,
    file_lock,
    stream_audio_reader,
)


class GCSAudioStorage:
    kind = "gcs"

    def __init__(self, settings, client=None):
        self.settings = settings
        self.client = client or storage.Client(project=settings.google_cloud_project)
        self.bucket = self.client.bucket(settings.gcs_bucket)
        self.root = (settings.local_data_dir / "cloud-run-work").resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    @staticmethod
    def _uuid(value):
        try:
            return str(UUID(str(value)))
        except ValueError:
            raise HTTPException(404, "작업을 찾을 수 없습니다.") from None

    def folder(self, job_id):
        folder = self.root / self._uuid(job_id)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        return folder

    def lock(self, job_id):
        return file_lock(self.folder(job_id) / ".lock")

    def object_name(self, job):
        return job.get("storage_object") or f"jobs/{self._uuid(job['id'])}/original.audio"

    def original_blob(self, job):
        return self.bucket.blob(self.object_name(job))

    def create_upload_session(self, job, origin):
        blob = self.original_blob(job)
        blob.metadata = {
            "sha256": job["sha256"], "job_id": job["id"],
            "project_id_sha256": hashlib.sha256(job["project_id"].encode()).hexdigest(),
        }
        return blob.create_resumable_upload_session(
            content_type="application/octet-stream", size=job["size_bytes"], origin=origin,
            if_generation_match=0,
        )

    def object_size(self, job):
        blob = self.original_blob(job)
        try:
            blob.reload()
        except NotFound:
            return 0
        metadata = blob.metadata or {}
        if metadata.get("sha256") != job["sha256"] or metadata.get("job_id") != job["id"]:
            raise HTTPException(409, "업로드 객체의 출처를 확인할 수 없습니다.")
        return int(blob.size or 0)

    def has_original(self, job):
        return self.object_size(job) == job["size_bytes"]

    def ensure_local(self, job):
        target = self.folder(job["id"]) / "original.audio"
        if target.is_file():
            with target.open("rb") as source:
                if target.stat().st_size == job["size_bytes"] and hashlib.file_digest(source, "sha256").hexdigest() == job["sha256"]:
                    return target
            target.unlink(missing_ok=True)
        temporary = target.with_suffix(".download")
        try:
            self.original_blob(job).download_to_filename(str(temporary))
            with temporary.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            if temporary.stat().st_size != job["size_bytes"] or digest != job["sha256"]:
                raise HTTPException(422, "GCS 원본의 크기 또는 SHA-256이 일치하지 않습니다.")
            temporary.replace(target)
            return target
        except NotFound:
            raise HTTPException(404, "GCS에서 원본 음성을 찾을 수 없습니다.") from None
        finally:
            temporary.unlink(missing_ok=True)

    def probe(self, path, job):
        from app.services.audio_storage import AudioStorage
        return AudioStorage.probe(self, path, job)

    def remove_original(self, job):
        try:
            self.original_blob(job).delete()
        except NotFound:
            pass
        self.cleanup_workspace(job["id"])

    def cleanup_workspace(self, job_id):
        folder = self.folder(job_id)
        resolved = folder.resolve()
        if resolved.parent == self.root and resolved != self.root:
            shutil.rmtree(resolved, ignore_errors=True)

    def check_space(self, extra):
        if shutil.disk_usage(self.root).free < extra + 64 * 1024 * 1024:
            raise HTTPException(507, "Cloud Run 임시 디스크 여유 공간이 부족합니다.")

    def result_name(self, job_id, run_id, key):
        return f"jobs/{self._uuid(job_id)}/runs/{self._uuid(run_id)}/{key}.json"

    def artifact_name(self, job_id, run_id, name):
        if name != "clova-source.xlsx":
            raise HTTPException(422, "허용되지 않은 실행 첨부 파일입니다.")
        return f"jobs/{self._uuid(job_id)}/runs/{self._uuid(run_id)}/{name}"

    def reserve_dispatch(self, job_id, run_id, provider, piece_index):
        name = f"jobs/{self._uuid(job_id)}/runs/{self._uuid(run_id)}/dispatch/{provider}-{piece_index:04d}"
        try:
            self.bucket.blob(name).upload_from_string(b"reserved", if_generation_match=0)
        except PreconditionFailed:
            return False
        return True

    def upload_result(self, job_id, run_id, key, data):
        blob = self.bucket.blob(self.result_name(job_id, run_id, key))
        try:
            blob.upload_from_string(data, content_type="application/json", if_generation_match=0)
        except PreconditionFailed:
            if blob.download_as_bytes() != data:
                raise HTTPException(409, "원본 응답은 덮어쓸 수 없습니다.") from None

    def download_result(self, job_id, run_id, key):
        try:
            return self.bucket.blob(self.result_name(job_id, run_id, key)).download_as_bytes()
        except NotFound:
            raise HTTPException(404, "저장된 제공자 결과가 없습니다.") from None

    def upload_artifact(self, job_id, run_id, name, data):
        blob = self.bucket.blob(self.artifact_name(job_id, run_id, name))
        try:
            blob.upload_from_string(
                data,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                if_generation_match=0,
            )
        except PreconditionFailed:
            if blob.download_as_bytes() != data:
                raise HTTPException(409, "업로드 원본은 덮어쓸 수 없습니다.") from None

    def download_artifact(self, job_id, run_id, name):
        try:
            return self.bucket.blob(self.artifact_name(job_id, run_id, name)).download_as_bytes()
        except NotFound:
            raise HTTPException(404, "저장된 업로드 원본이 없습니다.") from None

    def prepare_run(self, job_id, run_id):
        folder = self.folder(job_id) / "runs" / self._uuid(run_id)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        prefix = f"jobs/{self._uuid(job_id)}/runs/{self._uuid(run_id)}/"
        for blob in self.client.list_blobs(self.bucket, prefix=prefix):
            name = blob.name.removeprefix(prefix)
            if "/" not in name and (name.endswith(".json") or name == "clova-source.xlsx"):
                blob.download_to_filename(str(folder / name))
        return folder

    def stream_original(self, job, start=0, end=None, chunk_size=1024 * 1024, response_status=200):
        blob = self.original_blob(job)
        try:
            blob.reload()
        except NotFound:
            raise HTTPException(404, "GCS에서 원본 음성을 찾을 수 없습니다.") from None
        except Exception as error:
            status = 503 if isinstance(error, GoogleAPICallError) else 500
            raise OriginalAudioStreamFailure(
                "gcs_metadata", type(error).__name__, status
            ) from None
        metadata = blob.metadata or {}
        if not isinstance(metadata, dict):
            raise HTTPException(409, "GCS 원본의 출처를 확인할 수 없습니다.")
        expected_project_hash = hashlib.sha256(job["project_id"].encode()).hexdigest()
        try:
            object_size = int(blob.size or 0)
        except (TypeError, ValueError):
            raise HTTPException(409, "GCS 원본의 크기를 확인할 수 없습니다.") from None
        if (
            metadata.get("sha256") != job["sha256"]
            or metadata.get("job_id") != job["id"]
            or metadata.get("project_id_sha256") != expected_project_hash
            or object_size != job["size_bytes"]
        ):
            raise HTTPException(409, "GCS 원본의 출처 또는 크기를 확인할 수 없습니다.")
        generation = blob.generation
        if generation is None:
            raise OriginalAudioStreamFailure(
                "gcs_metadata", "MissingGeneration", 503
            )
        pinned_blob = self.bucket.blob(self.object_name(job), generation=generation)
        try:
            source = pinned_blob.open("rb", chunk_size=chunk_size)
        except Exception as error:
            status = 503 if isinstance(error, GoogleAPICallError) else 500
            raise OriginalAudioStreamFailure(
                "stream_open", type(error).__name__, status
            ) from None
        return stream_audio_reader(
            source,
            start,
            end,
            chunk_size=chunk_size,
            response_status=response_status,
            is_retryable=lambda error: isinstance(error, GoogleAPICallError),
        )

