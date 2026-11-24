import hashlib
import json
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.audio_chunks import extract_chunk, offset_transcript, plan_chunks
from app.providers.contracts import normalize
from test_uploads import ADMIN, OTHER, OWNER, create, process, put, setup, wav_bytes


def ready(setup):
    client, app, path, settings = setup
    data = wav_bytes(2)
    job = create(client, path, data)[0].json()
    put(client, path, job, data)
    client.post(f"{path}/{job['id']}/complete", headers=OWNER)
    process(app)
    return client, app, f"{path}/{job['id']}/runs", settings, job


def run_all(app):
    for marker in app.state.jobs.storage.root.glob("*/runs/*/queue.json"):
        app.state.transcription.process_one(marker)


def submit(client, path, scenario="disagreement", **extra):
    payload = {"request_id": str(uuid4()), "scenario": scenario, **extra}
    return client.post(path, headers=OWNER, json=payload), payload


def test_success_raw_immutable_and_restart_results(setup):
    client, app, path, settings, job = ready(setup)
    response, payload = submit(client, path)
    assert response.status_code == 202
    run = response.json()
    assert run["status"] == "QUEUED" and run["external_asr_calls"] == 0
    assert client.post(path, headers=OWNER, json=payload).json()["id"] == run["id"]
    assert submit(client, path)[0].status_code == 409
    restarted = create_app(settings)
    run_all(restarted)
    recovered = TestClient(restarted)
    saved = recovered.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["status"] == "SUCCEEDED" and saved["audio_processed"] is False
    assert all(state["attempts"] == 1 for state in saved["providers"].values())
    for provider in saved["providers"]:
        result = recovered.get(f"{path}/{run['id']}/results/{provider}", headers=OWNER)
        assert result.status_code == 200 and result.json()["mode"] == "mock"
        assert result.json()["transcript"]["segments"][0]["timestamp_source"] == "mock"
    original = recovered.get(f"{path}/{run['id']}/results/cloudflare", headers=OWNER).json()
    with pytest.raises(HTTPException):
        app.state.transcription.write_result(saved, "cloudflare", {**original, "raw": {"changed": True}})
    for outsider in (OTHER, ADMIN):
        assert recovered.get(path, headers=outsider).status_code == 404
        assert recovered.get(f"{path}/{run['id']}/results/cloudflare", headers=outsider).status_code == 404
    assert (app.state.jobs.storage.folder(job["id"]) / "original.audio").is_file()


def test_partial_retry_preserves_original_success(setup):
    client, app, path, _, _ = ready(setup)
    run = submit(client, path, "partial_failure")[0].json()
    run_all(app)
    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["status"] == "PARTIAL" and saved["providers"]["google"]["status"] == "FAILED"
    before = client.get(f"{path}/{run['id']}/results/cloudflare", headers=OWNER).content
    retry = submit(client, path, "success", retry_of=run["id"])[0].json()
    run_all(app)
    fixed = client.get(f"{path}/{retry['id']}", headers=OWNER).json()
    assert fixed["status"] == "SUCCEEDED"
    assert fixed["providers"]["cloudflare"]["inherited"] is True
    assert fixed["providers"]["cloudflare"]["attempts"] == 0
    assert fixed["providers"]["google"]["attempts"] == 1
    assert client.get(f"{path}/{run['id']}/results/cloudflare", headers=OWNER).content == before
    assert client.get(f"{path}/{retry['id']}/results/cloudflare", headers=OWNER).content == before


def test_unconfirmed_failure_cancel_and_recovery(setup):
    client, app, path, settings, _ = ready(setup)
    unknown = submit(client, path, "timeout")[0].json()
    run_all(app)
    saved = client.get(f"{path}/{unknown['id']}", headers=OWNER).json()
    assert saved["providers"]["google"]["status"] == "UNKNOWN"
    assert submit(client, path, "success", retry_of=unknown["id"])[0].status_code == 409
    cancelled = submit(client, path)[0].json()
    assert client.post(f"{path}/{cancelled['id']}/cancel", headers=OWNER).json()["cancel_requested"] is True
    run_all(create_app(settings))
    saved = client.get(f"{path}/{cancelled['id']}", headers=OWNER).json()
    assert saved["status"] == "CANCELLED"
    assert all(state["status"] == "CANCELLED" for state in saved["providers"].values())


def test_missing_queue_and_provider_commit_crash_recovery(setup, monkeypatch):
    client, app, path, settings, _ = ready(setup)
    run = submit(client, path, "success")[0].json()
    folder = app.state.transcription.folder(run["job_id"], run["id"])
    (folder / "queue.json").unlink()
    assert client.get(path, headers=OWNER).status_code == 200
    assert (folder / "queue.json").exists()
    original = app.state.transcription.simulate("cloudflare", "success")
    digest = app.state.transcription.write_result(run, "cloudflare", original)
    restarted = create_app(settings)
    simulation = restarted.state.transcription.simulate
    calls = []
    def count(provider, scenario):
        calls.append(provider)
        return simulation(provider, scenario)
    monkeypatch.setattr(restarted.state.transcription, "simulate", count)
    run_all(restarted)
    assert "cloudflare" not in calls
    saved = client.get(f"{path}/{run['id']}", headers=OWNER).json()
    assert saved["providers"]["cloudflare"]["result_sha256"] == digest
    assert saved["status"] == "SUCCEEDED"


def test_tampered_result_and_request_mode_rejected(setup):
    client, app, path, _, _ = ready(setup)
    assert submit(client, path, mode="live")[0].status_code == 422
    assert submit(client, path, allow_external=True)[0].status_code == 422
    run = submit(client, path, "success")[0].json()
    run_all(app)
    target = app.state.transcription.folder(run["job_id"], run["id"]) / "cloudflare.json"
    target.write_text('{"modified":true}', encoding="utf-8")
    assert client.get(f"{path}/{run['id']}/results/cloudflare", headers=OWNER).status_code == 409


def test_chunk_plan_offsets_and_actual_decodable_slice(setup):
    _, app, _, _, job = ready(setup)
    pieces = plan_chunks(61000)
    assert [(p.start_ms, p.end_ms) for p in pieces] == [(0, 30000), (29000, 59000), (58000, 61000)]
    for i, part in enumerate(pieces[1:]):
        assert part.start_ms == pieces[i].end_ms - 1000
    piece = plan_chunks(1000)[0]
    target = extract_chunk(app.state.jobs.storage, job, piece)
    assert target.read_bytes().startswith(b"RIFF") and target.stat().st_size < 2 * 1024 * 1024
    target.unlink()
    with pytest.raises(ValueError):
        plan_chunks(5000, chunk_ms=30000, overlap_ms=30000)
    original = normalize("openrouter", "fixture", {"text": "어, 아니야.", "segments": [{"text": "어, 아니야.", "start": 1, "end": 2}]})
    moved = offset_transcript(original, pieces[1])
    assert moved.segments[0].start_ms == 30000 and original.segments[0].start_ms == 1000
    unknown = normalize("openrouter", "fixture", {"text": "어, 3 kg이야."})
    coarse = offset_transcript(unknown, pieces[1])
    assert coarse.segments[0].timestamp_source == "chunk" and coarse.segments[0].start_ms == 29000
