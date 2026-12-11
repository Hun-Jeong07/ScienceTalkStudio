import hashlib
import io
from uuid import uuid4

from fastapi.testclient import TestClient
from google.api_core.exceptions import ServiceUnavailable

from app.config import Settings
from app.main import create_app
from app.repositories.local import LocalRepository
from app.schemas.models import now
from app.services.gcs_storage import GCSAudioStorage

ORIGIN = "https://studio.example"
OWNER = {"Authorization": "Bearer mock-researcher"}


class MemoryReader(io.BytesIO):
    def __init__(self, value, fail_read_call=None):
        super().__init__(value)
        self.fail_read_call = fail_read_call
        self.read_calls = 0

    def read(self, size=-1):
        if self.read_calls == self.fail_read_call:
            raise RuntimeError("PRIVATE_AUDIO_READ_DETAIL")
        self.read_calls += 1
        return super().read(size)


class MemoryBlob:
    def __init__(self, name, objects):
        self.name = name
        self.objects = objects
        self.metadata = None
        self.size = None

    def reload(self):
        value = self.objects.get(self.name)
        if value is None:
            from google.api_core.exceptions import NotFound

            raise NotFound("fixture object missing")
        if error := value.get("reload_error"):
            raise error
        self.metadata = value["metadata"]
        self.size = len(value["data"])

    def open(self, mode, chunk_size):
        value = self.objects[self.name]
        if error := value.get("open_error"):
            raise error
        return MemoryReader(value["data"], value.get("fail_read_call"))


class MemoryBucket:
    def __init__(self, objects):
        self.objects = objects

    def blob(self, name):
        return MemoryBlob(name, self.objects)


class MemoryStorageClient:
    def __init__(self):
        self.objects = {}

    def bucket(self, name):
        return MemoryBucket(self.objects)


def create_audio_app(tmp_path, audio):
    settings = Settings(
        _env_file=None,
        app_env="test",
        auth_mode="mock",
        local_data_dir=tmp_path,
        allowed_origins=[ORIGIN],
    )
    repository = LocalRepository(tmp_path)
    storage_client = MemoryStorageClient()
    storage = GCSAudioStorage(settings, client=storage_client)
    app = create_app(settings, repository=repository, storage=storage)
    client = TestClient(app, raise_server_exceptions=False)
    project = client.post(
        "/api/v1/projects", headers=OWNER, json={"title": "모의 GCS 오디오"}
    ).json()

    job_id = str(uuid4())
    object_name = f"jobs/{job_id}/original.audio"
    digest = hashlib.sha256(audio).hexdigest()
    storage_client.objects[object_name] = {
        "data": audio,
        "metadata": {"sha256": digest, "job_id": job_id},
    }
    timestamp = now()
    app.state.jobs.repo.create(
        {
            "id": job_id,
            "project_id": project["id"],
            "owner_uid": "local-researcher",
            "file_name": "fixture.wav",
            "size_bytes": len(audio),
            "sha256": digest,
            "consent": "authorized_non_student",
            "status": "READY",
            "uploaded_bytes": len(audio),
            "archived": False,
            "revision": 1,
            "created_at": timestamp,
            "updated_at": timestamp,
            "expires_at": timestamp,
            "storage": "gcs_private",
            "storage_object": object_name,
            "audio": {
                "format": "wav",
                "codec": "pcm_s16le",
                "duration_seconds": 1,
                "sample_rate": 16000,
                "channels": 1,
            },
        }
    )
    path = f"/api/v1/projects/{project['id']}/jobs/{job_id}/audio"
    return client, app, path, storage_client, object_name, audio


def test_gcs_original_audio_streams_full_and_range_responses_with_cors(tmp_path):
    audio = bytes(range(256)) * 5000
    client, _, path, _, _, _ = create_audio_app(tmp_path, audio)
    headers = {**OWNER, "Origin": ORIGIN}

    full = client.get(path, headers=headers)
    assert full.status_code == 200
    assert full.content == audio
    assert full.headers["content-type"] == "audio/wav"
    assert full.headers["content-length"] == str(len(audio))
    assert full.headers["access-control-allow-origin"] == ORIGIN

    ranged = client.get(path, headers={**headers, "Range": "bytes=17-42"})
    assert ranged.status_code == 206
    assert ranged.content == audio[17:43]
    assert ranged.headers["content-range"] == f"bytes 17-42/{len(audio)}"
    assert ranged.headers["content-length"] == "26"
    assert ranged.headers["access-control-allow-origin"] == ORIGIN


def test_gcs_metadata_mismatch_keeps_existing_error_and_auth_boundaries(tmp_path):
    audio = b"private synthetic audio"
    client, app, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, audio
    )
    storage_client.objects[object_name]["metadata"]["sha256"] = "0" * 64

    mismatch = client.get(path, headers={**OWNER, "Origin": ORIGIN})
    assert mismatch.status_code == 409
    assert mismatch.headers["access-control-allow-origin"] == ORIGIN

    unauthorized = client.get(path, headers={"Origin": ORIGIN})
    assert unauthorized.status_code == 401
    assert unauthorized.headers["access-control-allow-origin"] == ORIGIN

    outsider = client.get(
        path, headers={"Authorization": "Bearer mock-other", "Origin": ORIGIN}
    )
    assert outsider.status_code == 404
    assert outsider.headers["access-control-allow-origin"] == ORIGIN
    assert app.state.jobs.storage.kind == "gcs"


def test_gcs_size_mismatch_is_not_streamed(tmp_path):
    audio = b"synthetic audio"
    client, _, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, audio
    )
    storage_client.objects[object_name]["data"] += b"extra"

    response = client.get(path, headers={**OWNER, "Origin": ORIGIN})
    assert response.status_code == 404
    assert response.headers["access-control-allow-origin"] == ORIGIN


def test_invalid_response_metadata_is_logged_at_header_stage(tmp_path, caplog):
    client, app, path, _, _, _ = create_audio_app(tmp_path, b"synthetic audio")
    project_id, job_id = path.split("/")[4], path.split("/")[6]
    job = app.state.jobs.repo.get(project_id, job_id)
    app.state.jobs.repo.update(job, audio=None)

    response = client.get(path, headers={**OWNER, "Origin": ORIGIN})
    assert response.status_code == 500
    assert response.json() == {"detail": "원본 음성을 제공할 수 없습니다."}
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "stage=response_headers" in caplog.text
    assert "exception_type=TypeError" in caplog.text


def test_gcs_metadata_failure_logs_only_safe_fields_and_returns_cors_500(
    tmp_path, caplog
):
    audio = b"synthetic audio"
    client, _, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, audio
    )
    storage_client.objects[object_name]["reload_error"] = RuntimeError(
        "PRIVATE_AUDIO_READ_DETAIL"
    )

    response = client.get(path, headers={**OWNER, "Origin": ORIGIN})
    assert response.status_code == 500
    assert response.json() == {"detail": "원본 음성을 제공할 수 없습니다."}
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "stage=gcs_metadata" in caplog.text
    assert "exception_type=RuntimeError" in caplog.text
    assert "http_status=500" in caplog.text
    assert "PRIVATE_AUDIO_READ_DETAIL" not in caplog.text
    assert "mock-researcher" not in caplog.text


def test_google_storage_failure_returns_safe_503_without_exception_text(
    tmp_path, caplog
):
    client, _, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, b"synthetic audio"
    )
    storage_client.objects[object_name]["reload_error"] = ServiceUnavailable(
        "PRIVATE_GCS_ERROR_DETAIL"
    )

    response = client.get(path, headers={**OWNER, "Origin": ORIGIN})

    assert response.status_code == 503
    assert response.json() == {
        "detail": "저장소에 연결할 수 없습니다. 잠시 후 다시 시도하세요."
    }
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "stage=gcs_metadata" in caplog.text
    assert "exception_type=ServiceUnavailable" in caplog.text
    assert "http_status=503" in caplog.text
    assert "PRIVATE_GCS_ERROR_DETAIL" not in caplog.text


def test_gcs_stream_open_and_first_read_fail_before_response_with_safe_logs(
    tmp_path, caplog
):
    audio = b"synthetic audio"
    client, _, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, audio
    )
    storage_client.objects[object_name]["open_error"] = RuntimeError(
        "PRIVATE_AUDIO_OPEN_DETAIL"
    )

    opened = client.get(path, headers={**OWNER, "Origin": ORIGIN})
    assert opened.status_code == 500
    assert opened.headers["access-control-allow-origin"] == ORIGIN
    assert "stage=stream_open" in caplog.text
    assert "PRIVATE_AUDIO_OPEN_DETAIL" not in caplog.text

    storage_client.objects[object_name].pop("open_error")
    storage_client.objects[object_name]["fail_read_call"] = 0
    caplog.clear()
    read = client.get(path, headers={**OWNER, "Origin": ORIGIN})
    assert read.status_code == 500
    assert read.headers["access-control-allow-origin"] == ORIGIN
    assert "stage=stream_read" in caplog.text
    assert "response_started=false" in caplog.text
    assert "PRIVATE_AUDIO_READ_DETAIL" not in caplog.text


def test_gcs_read_failure_after_response_start_is_logged_and_not_completed(
    tmp_path, caplog
):
    audio = b"a" * (1024 * 1024 + 8)
    client, _, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, audio
    )
    storage_client.objects[object_name]["fail_read_call"] = 1

    response = client.get(path, headers={**OWNER, "Origin": ORIGIN})
    assert response.status_code == 200
    assert response.headers["content-length"] == str(len(audio))
    assert len(response.content) < len(audio)
    assert "stage=stream_read" in caplog.text
    assert "exception_type=RuntimeError" in caplog.text
    assert "http_status=200" in caplog.text
    assert "response_started=true" in caplog.text
    assert "PRIVATE_AUDIO_READ_DETAIL" not in caplog.text


def test_cors_wraps_unhandled_500_response(tmp_path):
    client, app, _, _, _, _ = create_audio_app(tmp_path, b"audio")

    def fail():
        raise RuntimeError("fixture-only failure")

    app.add_api_route("/test-unhandled", fail)
    response = client.get("/test-unhandled", headers={"Origin": ORIGIN})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == ORIGIN


def test_cors_allows_authorized_audio_get_preflight(tmp_path):
    client, _, path, _, _, _ = create_audio_app(tmp_path, b"audio")

    response = client.options(
        path,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "GET" in response.headers["access-control-allow-methods"]
