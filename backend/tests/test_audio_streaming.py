import hashlib
import io
from uuid import uuid4

from fastapi.testclient import TestClient
from google.api_core.exceptions import ServiceUnavailable

from app.config import Settings
from app.main import create_app
from app.repositories.local import LocalRepository
from app.schemas.models import now
from app.services.audio_storage import AUDIO_RANGE_MAX_BYTES, AudioStorage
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


class ZeroReader:
    def __init__(self, size):
        self.size = size
        self.position = 0
        self.closed = False

    def seek(self, position):
        self.position = position
        return position

    def read(self, size=-1):
        if self.closed:
            raise ValueError("read from closed fixture")
        length = self.size - self.position if size < 0 else min(size, self.size - self.position)
        if length <= 0:
            return b""
        self.position += length
        return b"\0" * length

    def close(self):
        self.closed = True


class MemoryBlob:
    def __init__(self, name, objects, generation=None):
        self.name = name
        self.objects = objects
        self.generation = generation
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
        self.size = value.get("size", len(value["data"]))
        self.generation = value.get("generation", "1")

    def open(self, mode, chunk_size):
        value = self.objects[self.name]
        value.setdefault("opened_generations", []).append(self.generation)
        if error := value.get("open_error"):
            raise error
        if reader_factory := value.get("reader_factory"):
            return reader_factory()
        return MemoryReader(value["data"], value.get("fail_read_call"))


class MemoryBucket:
    def __init__(self, objects):
        self.objects = objects

    def blob(self, name, generation=None):
        return MemoryBlob(name, self.objects, generation=generation)


class MemoryStorageClient:
    def __init__(self):
        self.objects = {}

    def bucket(self, name):
        return MemoryBucket(self.objects)


def create_audio_app(tmp_path, audio, storage_kind="gcs"):
    settings = Settings(
        _env_file=None,
        app_env="test",
        auth_mode="mock",
        local_data_dir=tmp_path,
        allowed_origins=[ORIGIN],
    )
    repository = LocalRepository(tmp_path)
    storage_client = MemoryStorageClient() if storage_kind == "gcs" else None
    storage = (
        GCSAudioStorage(settings, client=storage_client)
        if storage_client
        else AudioStorage(settings)
    )
    app = create_app(settings, repository=repository, storage=storage)
    client = TestClient(app, raise_server_exceptions=False)
    project = client.post(
        "/api/v1/projects", headers=OWNER, json={"title": "모의 GCS 오디오"}
    ).json()

    job_id = str(uuid4())
    object_name = f"jobs/{job_id}/original.audio"
    digest = hashlib.sha256(audio).hexdigest()
    if storage_client:
        storage_client.objects[object_name] = {
            "data": audio,
            "metadata": {
                "sha256": digest,
                "job_id": job_id,
                "project_id_sha256": hashlib.sha256(
                    project["id"].encode()
                ).hexdigest(),
            },
            "generation": "1",
        }
    else:
        (storage.folder(job_id) / "original.audio").write_bytes(audio)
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
    client, _, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, audio
    )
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
    assert "content-range" in ranged.headers["access-control-expose-headers"].lower()
    assert storage_client.objects[object_name]["opened_generations"] == ["1", "1"]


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
    assert response.status_code == 409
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
            "Access-Control-Request-Headers": "authorization, range",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "GET" in response.headers["access-control-allow-methods"]
    assert "range" in response.headers["access-control-allow-headers"].lower()


def test_large_audio_is_never_returned_as_an_unbounded_response(tmp_path):
    audio = b"a" * (AUDIO_RANGE_MAX_BYTES + 1024)
    client, _, path, _, _, _ = create_audio_app(tmp_path, audio)
    headers = {**OWNER, "Origin": ORIGIN}

    unbounded = client.get(path, headers=headers)
    assert unbounded.status_code == 400
    assert unbounded.headers["accept-ranges"] == "bytes"
    assert unbounded.headers["access-control-allow-origin"] == ORIGIN

    bounded = client.get(
        path,
        headers={**headers, "Range": "bytes=0-99999999"},
    )
    assert bounded.status_code == 206
    assert len(bounded.content) == AUDIO_RANGE_MAX_BYTES
    assert bounded.headers["content-length"] == str(AUDIO_RANGE_MAX_BYTES)
    assert bounded.headers["content-range"] == (
        f"bytes 0-{AUDIO_RANGE_MAX_BYTES - 1}/{len(audio)}"
    )
    assert bounded.headers["accept-ranges"] == "bytes"
    assert bounded.content == audio[:AUDIO_RANGE_MAX_BYTES]

    open_ended = client.get(
        path,
        headers={**headers, "Range": "bytes=17-"},
    )
    assert open_ended.status_code == 206
    assert len(open_ended.content) == AUDIO_RANGE_MAX_BYTES
    assert open_ended.headers["content-range"] == (
        f"bytes 17-{17 + AUDIO_RANGE_MAX_BYTES - 1}/{len(audio)}"
    )
    assert open_ended.content == audio[17 : 17 + AUDIO_RANGE_MAX_BYTES]


def test_operational_61587665_byte_audio_is_range_only(tmp_path):
    size = 61_587_665
    block = b"\0" * (1024 * 1024)
    digest = hashlib.sha256()
    remaining = size
    while remaining:
        piece = block[: min(len(block), remaining)]
        digest.update(piece)
        remaining -= len(piece)
    client, app, path, storage_client, object_name, _ = create_audio_app(
        tmp_path, b""
    )
    project_id, job_id = path.split("/")[4], path.split("/")[6]
    job = app.state.jobs.repo.get(project_id, job_id)
    expected_hash = digest.hexdigest()
    app.state.jobs.repo.update(job, size_bytes=size, sha256=expected_hash)
    storage_client.objects[object_name] = {
        "data": b"",
        "size": size,
        "reader_factory": lambda: ZeroReader(size),
        "metadata": {
            "sha256": expected_hash,
            "job_id": job_id,
            "project_id_sha256": hashlib.sha256(project_id.encode()).hexdigest(),
        },
        "generation": "fixture-generation",
    }
    headers = {**OWNER, "Origin": ORIGIN}

    unbounded = client.get(path, headers=headers)
    assert unbounded.status_code == 400
    assert unbounded.headers["accept-ranges"] == "bytes"

    first = client.get(path, headers={**headers, "Range": "bytes=0-"})
    assert first.status_code == 206
    assert len(first.content) == AUDIO_RANGE_MAX_BYTES
    assert first.headers["content-length"] == str(AUDIO_RANGE_MAX_BYTES)
    assert first.headers["content-range"] == (
        f"bytes 0-{AUDIO_RANGE_MAX_BYTES - 1}/{size}"
    )
    assert first.content == b"\0" * AUDIO_RANGE_MAX_BYTES


def test_suffix_range_and_invalid_ranges_have_bounded_or_416_responses(tmp_path):
    audio = b"b" * (AUDIO_RANGE_MAX_BYTES + 50)
    client, _, path, _, _, _ = create_audio_app(tmp_path, audio)
    headers = {**OWNER, "Origin": ORIGIN}

    suffix = client.get(path, headers={**headers, "Range": "bytes=-20"})
    assert suffix.status_code == 206
    assert suffix.content == audio[-20:]
    assert suffix.headers["content-range"] == f"bytes {len(audio)-20}-{len(audio)-1}/{len(audio)}"

    for value in ("bytes=0-1,4-5", f"bytes={len(audio)}-"):
        invalid = client.get(path, headers={**headers, "Range": value})
        assert invalid.status_code == 416
        assert invalid.headers["content-range"] == f"bytes */{len(audio)}"
        assert invalid.headers["accept-ranges"] == "bytes"
        assert invalid.headers["access-control-allow-origin"] == ORIGIN


def test_local_audio_storage_uses_the_same_range_limited_streaming_path(tmp_path):
    audio = b"local-fixture-audio"
    client, _, path, _, _, _ = create_audio_app(
        tmp_path, audio, storage_kind="local"
    )

    response = client.get(
        path,
        headers={**OWNER, "Origin": ORIGIN, "Range": "bytes=3-8"},
    )
    assert response.status_code == 206
    assert response.content == audio[3:9]
    assert response.headers["content-length"] == "6"
    assert response.headers["content-range"] == f"bytes 3-8/{len(audio)}"
    assert response.headers["access-control-allow-origin"] == ORIGIN


def test_local_audio_hash_is_checked_before_streaming_and_after_file_change(tmp_path):
    audio = b"original synthetic audio"
    client, app, path, _, _, _ = create_audio_app(
        tmp_path, audio, storage_kind="local"
    )
    headers = {**OWNER, "Origin": ORIGIN, "Range": "bytes=0-7"}

    original = client.get(path, headers=headers)
    assert original.status_code == 206, original.text
    assert original.content == audio[:8]

    job = app.state.jobs.repo.get(path.split("/")[4], path.split("/")[6])
    source_path = app.state.jobs.storage.folder(job["id"]) / "original.audio"
    source_path.write_bytes(b"x" * len(audio))

    changed = client.get(path, headers=headers)
    assert changed.status_code == 409
    assert changed.headers["access-control-allow-origin"] == ORIGIN
