import hashlib
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.contracts import ProviderFailure, normalize
from test_uploads import ADMIN, OTHER, OWNER, create, put, process, setup, wav_bytes

TEXT = " 어, 아니야. 3.0 kg은 그대로야. "


def prepare(setup, seconds=2):
    client, app, path, settings = setup
    data = wav_bytes(seconds)
    job = create(client, path, data)[0].json()
    assert put(client, path, job, data).status_code == 200
    client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    process(app)
    settings.asr_mode = "cloudflare"
    settings.cloudflare_account_id = "a" * 32
    from pydantic import SecretStr
    settings.cloudflare_api_token = SecretStr("test-only")
    return client, app, f"{path}/{job['id']}/runs", settings, job


def submit(client, path, **extra):
    payload = {"request_id": str(uuid4()), "consent": "cloudflare_authorized_non_student", **extra}
    return client.post(path + "/cloudflare", headers=OWNER, json=payload), payload


def process_runs(app):
    for marker in list(app.state.jobs.storage.root.glob("*/runs/*/queue.json")):
        app.state.transcription.process_one(marker)


def fake(audio):
    assert audio.startswith(b"RIFF")
    raw = {"success": True, "result": {"text": TEXT, "segments": [{"text": TEXT, "start": 0, "end": 1}]}}
    return raw, normalize("cloudflare", "@cf/openai/whisper-large-v3-turbo", raw)


def test_live_gate_consent_and_owner_required(setup):
    client, app, path, settings, _ = prepare(setup)
    settings.asr_mode = "mock"
    assert submit(client, path)[0].status_code == 503
    settings.asr_mode = "cloudflare"
    assert submit(client, path, consent="student")[0].status_code == 422
    assert submit(client, path, allow_external=True)[0].status_code == 422
    payload = {"request_id": str(uuid4()), "consent": "cloudflare_authorized_non_student"}
    for outsider in (OTHER, ADMIN):
        assert client.post(path + "/cloudflare", headers=outsider, json=payload).status_code == 404
    assert client.post(path + "/cloudflare", json=payload).status_code == 401


def test_multichunk_live_result_offsets_hash_and_restart(setup, monkeypatch):
    client, app, path, settings, job = prepare(setup, 61)
    calls = []
    def record(audio):
        calls.append(len(audio))
        return fake(audio)
    monkeypatch.setattr(app.state.transcription.live, "call", record)
    response, payload = submit(client, path)
    assert response.status_code == 202
    run = response.json()
    assert submit(client, path)[0].status_code == 409
    assert client.post(path + "/cloudflare", headers=OWNER, json=payload).json()["id"] == run["id"]
    process_runs(app)
    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["mode"] == "live" and saved["status"] == "SUCCEEDED"
    assert saved["external_asr_calls"] == len(calls) == 3 and saved["provider_charge_krw"] is None
    assert saved["providers"]["google"]["status"] == saved["providers"]["openrouter"]["status"] == "SKIPPED"
    result = client.get(f"{path}/{run['id']}/results/cloudflare", headers=OWNER)
    assert result.status_code == 200
    assert result.json()["transcript"]["text"] == "\n".join([TEXT] * 3)
    assert [s["start_ms"] for s in result.json()["transcript"]["segments"]] == [0, 30000, 60000]
    folder = app.state.transcription.folder(job["id"], run["id"])
    assert hashlib.sha256((folder / "cloudflare.json").read_bytes()).hexdigest() == saved["providers"]["cloudflare"]["result_sha256"]
    restarted = TestClient(create_app(settings))
    assert restarted.get(f"{path}/{run['id']}/results/cloudflare", headers=OWNER).json() == result.json()
    process_runs(restarted.app)
    assert len(calls) == 3 and not list(folder.glob("queue.json"))
    # 모의 재시도 API로 실제 실행을 넘겨도 실호출/합성 결과가 섞이지 않는다.
    assert client.post(path, headers=OWNER, json={"request_id": str(uuid4()), "retry_of": run["id"], "scenario": "success"}).status_code == 409


def test_timeout_not_retried_and_saved_chunks_preserved(setup, monkeypatch):
    client, app, path, _, job = prepare(setup, 31)
    calls = []
    def fail_second(audio):
        calls.append(1)
        if len(calls) == 2:
            raise ProviderFailure("RESULT_UNCONFIRMED", uncertain=True)
        return fake(audio)
    monkeypatch.setattr(app.state.transcription.live, "call", fail_second)
    run = submit(client, path)[0].json()
    process_runs(app)
    process_runs(app)
    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["status"] == "FAILED" and saved["providers"]["cloudflare"]["status"] == "UNKNOWN"
    assert saved["providers"]["cloudflare"]["completed_chunks"] == 1
    assert len(calls) == 2
    assert (app.state.transcription.folder(job["id"], run["id"]) / "chunk-0000.json").is_file()


def test_crash_after_dispatch_reservation_never_resends(setup, monkeypatch):
    client, app, path, settings, _ = prepare(setup)
    calls = []
    def crash(audio):
        calls.append(1)
        raise RuntimeError("simulated process interruption")
    monkeypatch.setattr(app.state.transcription.live, "call", crash)
    run = submit(client, path)[0].json()
    with pytest.raises(RuntimeError):
        process_runs(app)
    settings.cloudflare_account_id = "b" * 32
    restarted = create_app(settings)
    monkeypatch.setattr(restarted.state.transcription.live, "call", lambda _: pytest.fail("duplicate network call"))
    process_runs(restarted)
    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["providers"]["cloudflare"]["status"] == "UNKNOWN" and len(calls) == 1


def test_result_file_before_db_commit_recovers_without_call(setup, monkeypatch):
    client, app, path, settings, _ = prepare(setup)
    monkeypatch.setattr(app.state.transcription.live, "call", fake)
    run = submit(client, path)[0].json()
    progress = app.state.transcription.live.progress
    def interrupt(item, **changes):
        if changes.get("providers", {}).get("cloudflare", {}).get("completed_chunks") == 1:
            raise RuntimeError("saved file before db commit")
        return progress(item, **changes)
    monkeypatch.setattr(app.state.transcription.live, "progress", interrupt)
    with pytest.raises(RuntimeError):
        process_runs(app)
    restarted = create_app(settings)
    monkeypatch.setattr(restarted.state.transcription.live, "call", lambda _: pytest.fail("duplicate network call"))
    process_runs(restarted)
    assert client.get(f"{path}/{run['id']}", headers=OWNER).json()["status"] == "SUCCEEDED"


def test_daily_limit_and_cancel_never_send_extra_requests(setup, monkeypatch):
    client, app, path, settings, _ = prepare(setup)
    settings.cloudflare_daily_call_limit = 1
    calls = []
    def record(audio):
        calls.append(1)
        return fake(audio)
    monkeypatch.setattr(app.state.transcription.live, "call", record)
    submit(client, path)
    process_runs(app)
    limited = submit(client, path)[0].json()
    process_runs(app)
    assert client.get(f"{path}/{limited['id']}", headers=OWNER).json()["error_code"] == "LOCAL_DAILY_LIMIT"
    cancelled = submit(client, path)[0].json()
    client.post(f"{path}/{cancelled['id']}/cancel", headers=OWNER)
    process_runs(app)
    assert client.get(f"{path}/{cancelled['id']}", headers=OWNER).json()["status"] == "CANCELLED"
    assert len(calls) == 1


@pytest.mark.parametrize("reason", ["revoked", "hash", "disabled"])
def test_recheck_before_dispatch(setup, monkeypatch, reason):
    client, app, path, settings, job = prepare(setup)
    run = submit(client, path)[0].json()
    monkeypatch.setattr(app.state.transcription.live, "call", lambda _: pytest.fail("must not send audio"))
    if reason == "disabled":
        settings.asr_mode = "mock"
    elif reason == "hash":
        (app.state.jobs.storage.folder(job["id"]) / "original.audio").write_bytes(b"changed")
    else:
        repo = app.state.repo
        with repo.lock:
            data = repo.read()
            data["users"]["local-researcher"].update(approved=False, role="pending")
            repo.write(data)
    process_runs(app)
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["status"] == "FAILED"


def test_cloudflare_configuration_fails_closed():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Settings(_env_file=None, asr_mode="cloudflare")
    valid = Settings(_env_file=None, asr_mode="cloudflare", cloudflare_account_id="a" * 32, cloudflare_api_token="test-only")
    assert "test-only" not in repr(valid)
