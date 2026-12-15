import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from google.api_core.exceptions import PreconditionFailed

from app.config import Settings
from app.main import create_app
from app.repositories.local import LocalRepository
from app.schemas.jobs import UploadInput
from app.schemas.models import ProjectInput, User
from app.services.jobs import JobService
from app.services.cloud_tasks import CloudTaskAuthenticator, CloudTaskDispatcher
from app.services.gcs_storage import GCSAudioStorage


def production(**changes):
    values = dict(
        _env_file=None, app_env="production", auth_mode="firebase", asr_mode="multi",
        storage_backend="gcs", task_backend="cloud_tasks", firebase_project_id="sciencetalk-studio",
        google_cloud_project="project-1", google_cloud_location="global", gcs_bucket="private-audio",
        cloud_tasks_queue="asr", cloud_tasks_location="asia-northeast3",
        worker_url="https://api.example.run.app", worker_service_account="tasks@project-1.iam.gserviceaccount.com",
        cloudflare_account_id="a" * 32, cloudflare_api_token="secret", openrouter_api_key="secret",
        allowed_origins=["https://studio.example"],
    )
    values.update(changes)
    return Settings(**values)


def test_production_requires_durable_storage_tasks_and_https_worker():
    assert production().storage_backend == "gcs"
    with pytest.raises(ValueError, match="GCS 저장소"):
        production(storage_backend="local")
    with pytest.raises(ValueError, match="HTTPS"):
        production(worker_url="http://api.example.test")
    with pytest.raises(ValueError, match="production"):
        Settings(_env_file=None, storage_backend="gcs")


class Response:
    def __init__(self, status=200, data=None):
        self.status_code, self.data = status, data or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self.data


class Http:
    def __init__(self, response):
        self.response, self.calls = response, []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_cloud_task_uses_deterministic_name_oidc_and_treats_duplicate_as_success(monkeypatch):
    http = Http(Response(409))
    service = CloudTaskDispatcher(production(), client=http)
    monkeypatch.setattr(service, "_token", lambda: "adc")
    job = {"project_id": "p", "id": "00000000-0000-0000-0000-000000000001", "sha256": "b" * 64}
    result = service.enqueue_audio_validation(job)
    assert result["duplicate"] is True
    url, request = http.calls[0]
    assert url.endswith("/queues/asr/tasks")
    task = request["json"]["task"]
    assert task["name"].endswith(hashlib.sha256(f"p:{job['id']}:{job['sha256']}".encode()).hexdigest()[:32])
    assert task["httpRequest"]["oidcToken"] == {
        "serviceAccountEmail": "tasks@project-1.iam.gserviceaccount.com",
        "audience": "https://api.example.run.app",
    }
    payload = json.loads(__import__("base64").b64decode(task["httpRequest"]["body"]))
    assert payload == {"project_id": "p", "job_id": job["id"]}


def test_task_authenticator_requires_expected_verified_service_account():
    settings = production()
    valid = CloudTaskAuthenticator(settings, verifier=lambda token, request, audience: {
        "email": settings.worker_service_account, "email_verified": True, "aud": audience,
    })
    assert valid.verify("Bearer token")["email_verified"] is True
    wrong = CloudTaskAuthenticator(settings, verifier=lambda *args: {"email": "other@example.com", "email_verified": True})
    with pytest.raises(HTTPException) as error:
        wrong.verify("Bearer token")
    assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        valid.verify(None)
    assert error.value.status_code == 401


class Blob:
    def __init__(self, name, objects):
        self.name, self.objects, self.metadata, self.size = name, objects, None, None

    def create_resumable_upload_session(self, **kwargs):
        self.objects["session"] = {"name": self.name, "metadata": self.metadata, **kwargs}
        return "https://storage.googleapis.test/session-secret"

    def reload(self):
        if self.name not in self.objects:
            from google.api_core.exceptions import NotFound
            raise NotFound("missing")
        value = self.objects[self.name]
        self.size, self.metadata = len(value["data"]), value["metadata"]

    def download_to_filename(self, target):
        Path(target).write_bytes(self.objects[self.name]["data"])

    def upload_from_string(self, data, **kwargs):
        if self.name in self.objects and kwargs.get("if_generation_match") == 0:
            raise PreconditionFailed("exists")
        self.objects[self.name] = {"data": data, "metadata": {}}

    def download_as_bytes(self):
        return self.objects[self.name]["data"]


class Bucket:
    def __init__(self, objects):
        self.objects = objects

    def blob(self, name):
        return Blob(name, self.objects)


class StorageClient:
    def __init__(self):
        self.objects = {}

    def bucket(self, name):
        return Bucket(self.objects)


def test_gcs_session_binds_origin_metadata_and_immutable_results(tmp_path):
    client = StorageClient()
    service = GCSAudioStorage(production(local_data_dir=tmp_path), client=client)
    audio = b"RIFF-safe-fixture"
    job = {
        "id": "00000000-0000-0000-0000-000000000001", "project_id": "project-a",
        "size_bytes": len(audio), "sha256": hashlib.sha256(audio).hexdigest(),
        "storage_object": "jobs/00000000-0000-0000-0000-000000000001/original.audio",
    }
    assert service.create_upload_session(job, "https://studio.example").endswith("session-secret")
    session = client.objects["session"]
    assert session["origin"] == "https://studio.example" and session["size"] == len(audio)
    assert session["metadata"]["sha256"] == job["sha256"]
    client.objects[job["storage_object"]] = {"data": audio, "metadata": session["metadata"]}
    assert service.object_size(job) == len(audio)
    assert service.ensure_local(job).read_bytes() == audio
    run = "00000000-0000-0000-0000-000000000002"
    service.upload_result(job["id"], run, "google", b'{"ok":true}')
    service.upload_result(job["id"], run, "google", b'{"ok":true}')
    with pytest.raises(HTTPException, match="덮어쓸"):
        service.upload_result(job["id"], run, "google", b'{"ok":false}')


def test_production_contract_exposes_only_core_and_oidc_worker_routes(tmp_path):
    class StubStorage:
        kind = "gcs"
        root = tmp_path

    class StubDispatcher:
        pass

    app = create_app(
        production(local_data_dir=tmp_path), repository=LocalRepository(tmp_path), identity=object(),
        storage=StubStorage(), dispatcher=StubDispatcher(), task_auth=object(),
    )
    paths = app.openapi()["paths"]
    assert "/internal/tasks/audio-validation" in paths
    assert "/api/v1/projects/{project_id}/jobs/{job_id}/runs/multi" in paths
    assert "/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/transcript" in paths
    # Review comparison/evidence must remain available to the authenticated
    # Firebase editor in production; otherwise the panel fails with 404.
    assert "/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/comparison" in paths
    assert "/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/validation/preview" in paths
    assert "/api/v1/projects/{project_id}/science-terms" not in paths
    assert "/api/v1/transcripts/demo" not in paths


def test_job_switches_from_direct_gcs_upload_to_durable_validation_task(tmp_path):
    audio = b"validated-audio"

    class CloudStorage:
        kind = "gcs"
        root = tmp_path

        def __init__(self):
            self.uploaded = 0

        def lock(self, job_id):
            return nullcontext()

        def create_upload_session(self, job, origin):
            assert origin == "https://studio.example"
            return "https://storage.googleapis.test/session"

        def object_size(self, job):
            return self.uploaded

        def ensure_local(self, job):
            path = tmp_path / "original.audio"
            path.write_bytes(audio)
            return path

        def probe(self, path, job):
            return {"format": "wav", "codec": "pcm_s16le", "duration_seconds": 1.0,
                    "sample_rate": 16000, "channels": 1,
                    "stream_bitrate_bps": None, "container_bitrate_bps": None}

        def cleanup_workspace(self, job_id):
            pass

        def remove_original(self, job):
            pass

    class Dispatcher:
        def __init__(self):
            self.jobs = []

        def enqueue_audio_validation(self, job):
            self.jobs.append(job["id"])

    settings = Settings(_env_file=None, app_env="test", allowed_origins=["https://studio.example"], local_data_dir=tmp_path)
    repo, dispatcher = LocalRepository(tmp_path), Dispatcher()
    user = User(uid="owner", display_name="Owner", email="owner@example.com", role="researcher", approved=True)
    repo.ensure_user(user.model_dump(), initial_role="researcher")
    project = repo.create_project(user.uid, ProjectInput(title="GCS"))
    storage = CloudStorage()
    service = JobService(repo, settings, storage=storage, dispatcher=dispatcher)
    payload = UploadInput(request_id=uuid4(), file_name="audio.wav", size_bytes=len(audio),
                          sha256=hashlib.sha256(audio).hexdigest(), consent="authorized_non_student")
    job = service.create(project["id"], payload, user)
    assert job["storage"] == "gcs_private"
    assert service.upload_session(project["id"], job["id"], user, "https://studio.example")["url"].endswith("session")
    storage.uploaded = len(audio)
    validating = service.finish(project["id"], job["id"], user)
    assert validating["status"] == "VALIDATING" and dispatcher.jobs == [job["id"]]
    ready = service.process_cloud_validation(project["id"], job["id"])
    assert ready["status"] == "READY" and ready["audio"]["sample_rate"] == 16000

