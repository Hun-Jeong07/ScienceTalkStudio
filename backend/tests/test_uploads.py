import hashlib
import io
import json
import shutil
import subprocess
import wave
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.audio_storage import CHUNK_BYTES

OWNER = {"Authorization": "Bearer mock-researcher"}
OTHER = {"Authorization": "Bearer mock-other"}
ADMIN = {"Authorization": "Bearer mock-admin"}


def wav_bytes(seconds=1):
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * (16000 * seconds))
    return output.getvalue()


@pytest.fixture
def setup(tmp_path):
    settings = Settings(_env_file=None, app_env="test", local_data_dir=tmp_path)
    app = create_app(settings)
    client = TestClient(app)  # 작업자는 테스트가 명시적으로 한 단계씩 실행한다.
    project = client.post("/api/v1/projects", headers=OWNER, json={"title": "음성 검증"}).json()
    return client, app, f"/api/v1/projects/{project['id']}/jobs", settings


def create(client, path, content, name="synthetic.wav", **changes):
    payload = {"request_id": str(uuid4()), "file_name": name, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "consent": "authorized_non_student", **changes}
    return client.post(path, headers=OWNER, json=payload), payload


def put(client, path, job, content, offset=0, headers=None):
    return client.put(f"{path}/{job['id']}/audio?offset={offset}", content=content, headers={**(headers or OWNER), "Content-Type": "application/octet-stream"})


def process(app):
    for marker in app.state.jobs.storage.root.glob("*/queue.json"):
        app.state.jobs.process_one(marker)


def test_real_wav_persistence_private_download_and_restart(setup):
    client, app, path, settings = setup
    data = wav_bytes()
    response, _ = create(client, path, data)
    assert response.status_code == 201
    job = response.json()
    assert job["status"] == "UPLOADING"
    assert put(client, path, job, data).json()["uploaded_bytes"] == len(data)
    complete = client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    assert complete.status_code == 202 and complete.json()["status"] == "VALIDATING"
    # 큐를 등록한 프로세스가 사라져도 새 앱의 작업자가 처리한다.
    restarted_app = create_app(settings)
    process(restarted_app)
    restarted = TestClient(restarted_app)
    saved = restarted.get(f"{path}/{job['id']}", headers=OWNER).json()
    assert saved["status"] == "READY"
    assert saved["audio"]["duration_seconds"] == 1
    assert saved["audio"]["sample_rate"] == 16000
    assert restarted.get(f"{path}/{job['id']}/audio", headers=OWNER).content == data
    assert restarted.get(f"{path}/{job['id']}/audio").status_code == 401
    for outsider in (OTHER, ADMIN):
        assert restarted.get(f"{path}/{job['id']}", headers=outsider).status_code == 404
        assert restarted.get(f"{path}/{job['id']}/audio", headers=outsider).status_code == 404
    assert not list(app.state.jobs.storage.root.rglob("*.chunk"))


def test_job_archive_hides_from_default_list_and_restore_preserves_audio(setup):
    client, app, path, _ = setup
    data = wav_bytes()
    job = create(client, path, data)[0].json()
    assert put(client, path, job, data).status_code == 200
    assert client.post(f"{path}/{job['id']}/complete", headers=OWNER).status_code == 202
    process(app)
    ready = client.get(f"{path}/{job['id']}", headers=OWNER).json()

    archived = client.post(
        f"{path}/{job['id']}/archive",
        headers=OWNER,
        json={"revision": ready["revision"]},
    )
    assert archived.status_code == 200 and archived.json()["archived"] is True
    assert client.get(path, headers=OWNER).json()["items"] == []
    archived_list = client.get(f"{path}?archived=true", headers=OWNER).json()["items"]
    assert [item["id"] for item in archived_list] == [job["id"]]
    assert client.get(f"{path}/{job['id']}/audio", headers=OWNER).content == data
    assert app.state.jobs.storage.has_original(ready)
    assert client.post(
        f"{path}/{job['id']}/archive",
        headers=OWNER,
        json={"revision": ready["revision"]},
    ).status_code == 409
    assert client.post(
        f"{path}/{job['id']}/archive",
        headers=OTHER,
        json={"revision": archived.json()["revision"]},
    ).status_code == 404

    restored = client.post(
        f"{path}/{job['id']}/restore",
        headers=OWNER,
        json={"revision": archived.json()["revision"]},
    )
    assert restored.status_code == 200 and restored.json()["archived"] is False
    assert [item["id"] for item in client.get(path, headers=OWNER).json()["items"]] == [
        job["id"]
    ]


def test_uploading_job_cannot_be_archived_and_stale_revision_conflicts(setup):
    client, _, path, _ = setup
    job = create(client, path, wav_bytes())[0].json()
    assert client.post(
        f"{path}/{job['id']}/archive",
        headers=OWNER,
        json={"revision": job["revision"]},
    ).status_code == 409
    assert client.post(
        f"{path}/{job['id']}/archive",
        headers=OWNER,
        json={"revision": job["revision"] + 1},
    ).status_code == 409


def test_chunks_retries_and_restart_restore_only_complete_chunks(setup):
    client, app, path, settings = setup
    data = b"a" * CHUNK_BYTES + b"b" * 100
    job = create(client, path, data)[0].json()
    assert put(client, path, job, data[:CHUNK_BYTES]).status_code == 200
    assert put(client, path, job, data[:CHUNK_BYTES]).status_code == 200
    assert put(client, path, job, b"z" * CHUNK_BYTES).status_code == 409
    assert put(client, path, job, b"b" * 99, CHUNK_BYTES).status_code == 400
    restarted = TestClient(create_app(settings))
    assert restarted.get(f"{path}/{job['id']}", headers=OWNER).json()["uploaded_bytes"] == CHUNK_BYTES
    assert put(restarted, path, job, data[CHUNK_BYTES:], CHUNK_BYTES).status_code == 200
    assert not list(app.state.jobs.storage.root.rglob("*.part"))


@pytest.mark.parametrize("case", ["size", "consent", "extension", "extra", "empty"])
def test_upload_input_constraints(setup, case):
    client, _, path, settings = setup
    args = {"size": {"size_bytes": settings.upload_max_bytes + 1}, "consent": {"consent": "student"}, "extension": {"name": "test.exe"}, "extra": {"owner_uid": "attacker"}, "empty": {"size_bytes": 0}}[case]
    assert create(client, path, b"x", **args)[0].status_code in (413, 422)


def test_wrong_hash_and_disguised_files_fail_without_original(setup):
    client, app, path, _ = setup
    for data, digest in [(wav_bytes(), "0" * 64), (b"not audio", None)]:
        job = create(client, path, data, **({"sha256": digest} if digest else {}))[0].json()
        assert put(client, path, job, data).status_code == 200
        client.post(f"{path}/{job['id']}/complete", headers=OWNER)
        process(app)
        failed = client.get(f"{path}/{job['id']}", headers=OWNER).json()
        assert failed["status"] == "FAILED" and failed["error"]
        assert client.get(f"{path}/{job['id']}/audio", headers=OWNER).status_code == 404
    assert not list(app.state.jobs.storage.root.rglob("*.chunk"))


def test_cancel_expire_and_create_idempotence(setup):
    client, app, path, _ = setup
    data = wav_bytes()
    response, payload = create(client, path, data)
    job = response.json()
    assert client.post(path, headers=OWNER, json=payload).json()["id"] == job["id"]
    assert client.post(path, headers=OWNER, json={**payload, "sha256": "f" * 64}).status_code == 409
    assert client.post(f"{path}/{job['id']}/complete", headers=OWNER).status_code == 409
    assert client.post(f"{path}/{job['id']}/cancel", headers=OWNER).json()["status"] == "CANCELLED"
    assert put(client, path, job, data).status_code == 409
    expired = create(client, path, data)[0].json()
    app.state.jobs.repo.update(expired, expires_at="2000-01-01T00:00:00+00:00")
    assert client.get(f"{path}/{expired['id']}", headers=OWNER).json()["status"] == "EXPIRED"
    assert put(client, path, expired, data).status_code == 409


def test_pending_shared_read_only_archive_and_size_guards(setup):
    client, app, path, _ = setup
    job, payload = create(client, path, wav_bytes())
    job = job.json()
    assert client.post(path, headers={"Authorization": "Bearer mock-pending"}, json=payload).status_code == 403
    other = client.get("/api/v1/me", headers=OTHER).json()
    project_path = path.removesuffix("/jobs")
    assert client.post(project_path + "/collaborators", headers=OWNER, json={"email": other["email"], "revision": 1}).status_code == 200
    assert client.get(path, headers=OTHER).status_code == 200
    assert client.post(path, headers=OTHER, json=payload).status_code == 404
    assert put(client, path, job, wav_bytes(), headers=OTHER).status_code == 404
    assert client.post(f"{path}/{job['id']}/cancel", headers=OTHER).status_code == 404
    assert put(client, path, job, wav_bytes() + b"x").status_code == 413
    assert client.get(f"{path}/{job['id']}", headers=OWNER).json()["uploaded_bytes"] == 0
    assert client.request("DELETE", project_path, headers=OWNER, json={"revision": 2}).status_code == 200
    assert client.post(path, headers=OWNER, json=payload).status_code == 409


def test_local_disk_budget_and_duration_limit(setup):
    client, app, path, settings = setup
    data = wav_bytes(2)
    job = create(client, path, data)[0].json()
    settings.upload_disk_limit_bytes = 1
    assert put(client, path, job, data).status_code == 507
    settings.upload_disk_limit_bytes = 1024 * 1024
    settings.upload_max_seconds = 1
    assert put(client, path, job, data).status_code == 200
    client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    process(app)
    assert client.get(f"{path}/{job['id']}", headers=OWNER).json()["status"] == "FAILED"


def test_mp3_metadata_and_path_name_sanitizing(setup, tmp_path):
    assert shutil.which("ffmpeg"), "FFmpeg/FFprobe가 필요합니다."
    client, app, path, _ = setup
    source, target = tmp_path / "fixture.wav", tmp_path / "fixture.mp3"
    source.write_bytes(wav_bytes())
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), str(target)], check=True)
    data = target.read_bytes()
    job = create(client, path, data, name="../../synthetic.mp3")[0].json()
    assert job["file_name"] == "synthetic.mp3"
    put(client, path, job, data)
    client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    process(app)
    assert client.get(f"{path}/{job['id']}", headers=OWNER).json()["audio"]["format"] == "mp3"


def test_missing_probe_can_retry_after_restart(setup):
    client, app, path, settings = setup
    data = wav_bytes()
    job = create(client, path, data)[0].json()
    put(client, path, job, data)
    settings.ffprobe_path = "missing-ffprobe-test-only"
    client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    process(app)
    assert client.get(f"{path}/{job['id']}", headers=OWNER).json()["status"] == "VALIDATING"
    settings.ffprobe_path = "ffprobe"
    process(create_app(settings))
    assert client.get(f"{path}/{job['id']}", headers=OWNER).json()["status"] == "READY"


def test_crash_before_queue_state_commit_and_original_publish_recovery(setup):
    client, app, path, settings = setup
    data = wav_bytes()
    job = create(client, path, data)[0].json()
    put(client, path, job, data)
    stored = app.state.jobs.repo.get(job["project_id"], job["id"])
    app.state.jobs.repo.update(stored, uploaded_bytes=0)
    assert client.get(f"{path}/{job['id']}", headers=OWNER).json()["uploaded_bytes"] == len(data)
    app.state.jobs.storage.queue(job)  # DB 상태 변경 직전 종료 상황
    assembled = app.state.jobs.storage.assemble(job)
    assembled.replace(app.state.jobs.storage.folder(job["id"]) / "original.audio")
    settings.upload_disk_limit_bytes = 2 * len(data) + 10000
    process(create_app(settings))
    assert client.get(f"{path}/{job['id']}", headers=OWNER).json()["status"] == "READY"


def test_expired_abandoned_upload_is_cleaned_without_a_browser_request(setup):
    client, app, path, _ = setup
    data = wav_bytes()
    job = create(client, path, data)[0].json()
    put(client, path, job, data)
    stored = app.state.jobs.repo.get(job["project_id"], job["id"])
    expired = app.state.jobs.repo.update(stored, expires_at="2000-01-01T00:00:00+00:00")
    marker = app.state.jobs.storage.folder(job["id"]) / "session.json"
    marker.write_text(json.dumps({key: expired[key] for key in ("project_id", "id", "expires_at")}), encoding="utf-8")
    app.state.jobs.expire_sessions()
    assert app.state.jobs.repo.get(job["project_id"], job["id"])["status"] == "EXPIRED"
    assert not list(app.state.jobs.storage.root.rglob("*.chunk"))
