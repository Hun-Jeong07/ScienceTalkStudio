import json
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from pydantic import SecretStr
from pydantic import ValidationError

from app.config import Settings
from app.providers.contracts import ProviderFailure, normalize
from test_uploads import OWNER, create, process, put, setup, wav_bytes


def prepare_multi(setup, duration=2):
    client, app, path, settings = setup
    data = wav_bytes(duration)
    job = create(client, path, data)[0].json()
    assert put(client, path, job, data).status_code == 200
    client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    process(app)
    settings.asr_mode = "multi"
    settings.cloudflare_account_id = "a" * 32
    settings.cloudflare_api_token = SecretStr("test-cloudflare")
    settings.google_cloud_project = "test-project"
    settings.google_cloud_location = "global"
    settings.openrouter_api_key = SecretStr("test-openrouter")
    return client, app, f"{path}/{job['id']}/runs", job


def fake(provider, audio):
    assert audio.startswith(b"RIFF")
    text = {"cloudflare": "클라우드플레어 원문", "google": "구글 원문", "openrouter": "오픈라우터 원문"}[provider]
    if provider == "cloudflare":
        raw = {"success": True, "result": {"text": text, "segments": [{"text": text, "start": 0, "end": 1}]}}
    elif provider == "google":
        raw = {"results": [{"alternatives": [{"transcript": text, "words": [{"startOffset": "0s", "endOffset": "1s", "speakerLabel": "1"}]}]}]}
    else:
        raw = {"text": text, "segments": [{"text": text, "start": 0, "end": 1}]}
    return raw, normalize(provider, "test-model", raw)


def test_uploaded_audio_runs_two_asrs_and_skips_openrouter(setup, monkeypatch):
    client, app, path, job = prepare_multi(setup)
    calls = []
    providers_started_together = threading.Barrier(2)

    def record(provider, audio):
        calls.append(provider)
        providers_started_together.wait(timeout=10)
        return fake(provider, audio)

    monkeypatch.setattr(app.state.transcription.multi, "call", record)
    response = client.post(path + "/multi", headers=OWNER, json={
        "request_id": str(uuid4()),
        "consent": "two_asr_authorized_non_student",
    })
    assert response.status_code == 202, response.text
    run = response.json()
    app.state.transcription.process_one(next(app.state.jobs.storage.root.glob("*/runs/*/queue.json")))
    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["status"] == "SUCCEEDED" and saved["audio_processed"] is True
    assert saved["external_asr_calls"] == 2 and set(calls) == {"cloudflare", "google"}
    assert saved["providers"]["openrouter"]["status"] == "SKIPPED"
    for provider in calls:
        result = client.get(f"{path}/{run['id']}/results/{provider}", headers=OWNER)
        assert result.status_code == 200 and result.json()["transcript"]["provider"] == provider

    review_path = f"{path}/{run['id']}/transcript"
    transcript = client.get(review_path, headers=OWNER).json()
    segment = transcript["segments"][0]
    assert transcript["source"]["provider"] == "consensus"
    assert len(segment["candidates"]) == 2 and segment["agreement"] == "PARTIAL_AGREEMENT"
    assert "원문" in segment["agreement_detail"]["common_words"]
    assert segment["speaker"] == "발화자 1"
    source_speaker_id = segment["speaker_id"]
    identity_preview = client.post(review_path + "/speakers/identity/preview", headers=OWNER, json={
        "operation": "MERGE", "source_speaker_id": source_speaker_id, "target_speaker_id": "speaker:teacher",
    })
    assert identity_preview.status_code == 200 and identity_preview.json()["affected_count"] == 1
    identity = client.post(review_path + "/speakers/identity", headers=OWNER, json={
        "request_id": str(uuid4()), "operation": "MERGE", "source_speaker_id": source_speaker_id,
        "target_speaker_id": "speaker:teacher", "segment_revisions": {segment["id"]: segment["revision"]},
    })
    assert identity.status_code == 200 and identity.json()["segments"][0]["speaker_id"] == "speaker:teacher"
    identity_event = next(item for item in client.get(review_path + "/history", headers=OWNER).json()["items"] if item.get("operation") == "SPEAKER_ID_MERGE")
    changed = identity.json()["segments"][0]
    undone = client.post(review_path + "/speakers/identity/undo", headers=OWNER, json={
        "request_id": str(uuid4()), "target_event_id": identity_event["id"], "segment_revisions": {changed["id"]: changed["revision"]},
    })
    assert undone.status_code == 200 and undone.json()["segments"][0]["speaker_id"] == source_speaker_id
    restored = undone.json()["segments"][0]
    redone = client.post(review_path + "/speakers/identity/redo", headers=OWNER, json={
        "request_id": str(uuid4()), "target_event_id": identity_event["id"], "segment_revisions": {restored["id"]: restored["revision"]},
    })
    assert redone.status_code == 200 and redone.json()["segments"][0]["speaker_id"] == "speaker:teacher"
    transcript = redone.json()
    segment = transcript["segments"][0]
    rename_payload = {
        "request_id": str(uuid4()), "from_speaker": "발화자 1", "to_speaker": "교사",
        "segment_revisions": {item["id"]: item["revision"] for item in transcript["segments"]},
    }
    renamed = client.post(review_path + "/speakers/rename", headers=OWNER, json=rename_payload)
    assert renamed.status_code == 200 and {item["speaker"] for item in renamed.json()["segments"]} == {"교사"}
    assert client.post(review_path + "/speakers/rename", headers=OWNER, json=rename_payload).json() == renamed.json()
    segment = renamed.json()["segments"][0]
    edited = client.patch(f"{review_path}/segments/{segment['id']}", headers=OWNER, json={
        "request_id": str(uuid4()), "revision": segment["revision"], "text": "검토자가 수정한 문장",
        "speaker": "교사", "status": "REVIEWED",
    })
    assert edited.status_code == 200 and edited.json()["text"] == "검토자가 수정한 문장"
    assert client.get(review_path, headers=OWNER).json()["segments"][0]["text"] == "검토자가 수정한 문장"


def test_multi_asr_processes_three_chunks_per_provider_concurrently_and_saves_in_order(setup, monkeypatch):
    client, app, path, _ = prepare_multi(setup, duration=65)
    lock = threading.Lock()
    providers = ("cloudflare", "google")
    calls = {provider: 0 for provider in providers}
    active = {provider: 0 for provider in providers}
    max_active = {provider: 0 for provider in providers}
    barriers = {provider: threading.Barrier(3) for provider in providers}

    def record(provider, audio):
        with lock:
            calls[provider] += 1
            call_number = calls[provider]
            active[provider] += 1
            max_active[provider] = max(max_active[provider], active[provider])
        try:
            if call_number <= 3:
                barriers[provider].wait(timeout=10)
            return fake(provider, audio)
        finally:
            with lock:
                active[provider] -= 1

    monkeypatch.setattr(app.state.transcription.multi, "call", record)
    response = client.post(path + "/multi", headers=OWNER, json={
        "request_id": str(uuid4()),
        "consent": "two_asr_authorized_non_student",
    })
    assert response.status_code == 202, response.text
    run = response.json()
    marker = next(app.state.jobs.storage.root.glob("*/runs/*/queue.json"))
    app.state.transcription.process_one(marker)

    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["status"] == "SUCCEEDED"
    assert saved["external_asr_calls"] == 6
    for provider in providers:
        assert calls[provider] == 3
        assert max_active[provider] == 3
        assert saved["providers"][provider]["completed_chunks"] == 3
        assert saved["providers"][provider]["attempts"] == 3
        result = client.get(f"{path}/{run['id']}/results/{provider}", headers=OWNER).json()
        assert [chunk["piece"]["index"] for chunk in result["raw"]["chunks"]] == [0, 1, 2]
        assert [segment["start_ms"] for segment in result["transcript"]["segments"]] == [0, 30000, 60000]
    assert saved["providers"]["openrouter"]["status"] == "SKIPPED"


def test_multi_asr_stops_queued_chunks_after_provider_failure(setup, monkeypatch):
    client, app, path, _ = prepare_multi(setup, duration=125)
    cloudflare_barrier = threading.Barrier(3)
    lock = threading.Lock()
    calls = {provider: 0 for provider in ("cloudflare", "google")}

    def record(provider, audio):
        with lock:
            calls[provider] += 1
            call_number = calls[provider]
        if provider == "cloudflare" and call_number <= 3:
            cloudflare_barrier.wait(timeout=10)
            if call_number == 1:
                raise ProviderFailure("REQUEST_REJECTED")
        return fake(provider, audio)

    monkeypatch.setattr(app.state.transcription.multi, "call", record)
    response = client.post(path + "/multi", headers=OWNER, json={
        "request_id": str(uuid4()),
        "consent": "two_asr_authorized_non_student",
    })
    assert response.status_code == 202, response.text
    run = response.json()
    marker = next(app.state.jobs.storage.root.glob("*/runs/*/queue.json"))
    app.state.transcription.process_one(marker)

    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["status"] == "PARTIAL"
    assert calls["cloudflare"] == 3
    assert saved["providers"]["cloudflare"]["status"] == "FAILED"
    assert saved["providers"]["cloudflare"]["error_code"] == "REQUEST_REJECTED"
    assert saved["providers"]["google"]["status"] == "SUCCEEDED"
    assert saved["providers"]["openrouter"]["status"] == "SKIPPED"


def test_provider_failure_emits_safe_structured_log(setup, monkeypatch, capsys):
    client, app, path, _ = prepare_multi(setup)

    def record(provider, audio):
        if provider == "google":
            raise ProviderFailure("REQUEST_REJECTED", http_status=400, failure_stage="transcript_field")
        return fake(provider, audio)

    monkeypatch.setattr(app.state.transcription.multi, "call", record)
    response = client.post(path + "/multi", headers=OWNER, json={
        "request_id": str(uuid4()),
        "consent": "two_asr_authorized_non_student",
    })
    assert response.status_code == 202, response.text
    run = response.json()
    app.state.transcription.process_one(next(app.state.jobs.storage.root.glob("*/runs/*/queue.json")))

    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert records == [{
        "provider": "google",
        "run_id": run["id"],
        "chunk_index": 0,
        "error_code": "REQUEST_REJECTED",
        "http_status": 400,
        "failure_stage": "transcript_field",
    }]


def test_google_adc_credentials_are_initialized_and_refreshed_once_concurrently(setup, monkeypatch):
    _, app, _, _ = prepare_multi(setup)
    import google.auth

    class Credentials:
        token = None
        refresh_count = 0

        @property
        def valid(self):
            return self.token is not None

        def refresh(self, _request):
            self.refresh_count += 1
            self.token = "test-token"

    credentials = Credentials()
    default_calls = []

    def default_credentials(**_):
        default_calls.append(True)
        return credentials, None

    monkeypatch.setattr(google.auth, "default", default_credentials)
    barrier = threading.Barrier(2)

    def fetch_token():
        barrier.wait(timeout=10)
        return app.state.transcription.multi.google_token()

    with ThreadPoolExecutor(max_workers=2) as executor:
        tokens = list(executor.map(lambda _: fetch_token(), range(2)))

    assert tokens == ["test-token", "test-token"]
    assert len(default_calls) == 1
    assert credentials.refresh_count == 1


def test_multi_endpoint_requires_explicit_two_provider_consent(setup):
    client, _, path, _ = prepare_multi(setup)
    response = client.post(path + "/multi", headers=OWNER, json={
        "request_id": str(uuid4()), "consent": "cloudflare_authorized_non_student",
    })
    assert response.status_code == 422


def test_new_live_openrouter_dispatch_is_hard_disabled(setup, monkeypatch):
    _, app, _, _ = prepare_multi(setup)
    monkeypatch.setattr(app.state.transcription.multi.settings, "app_env", "production")
    with pytest.raises(ProviderFailure) as error:
        app.state.transcription.multi.call("openrouter", b"RIFF")
    assert error.value.code == "PROVIDER_DISABLED"


def test_multi_configuration_requires_cloudflare_and_google_only():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="test", asr_mode="multi")
    configured = Settings(
        _env_file=None,
        app_env="test",
        asr_mode="multi",
        cloudflare_account_id="a" * 32,
        cloudflare_api_token="test-cloudflare",
        google_cloud_project="test-project",
        google_cloud_location="global",
    )
    assert configured.asr_mode == "multi" and "test-openrouter" not in repr(configured)
