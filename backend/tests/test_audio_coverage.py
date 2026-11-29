from array import array
import hashlib
import io
import json
import math
import subprocess
import wave

import pytest

from app.main import create_app
from fastapi.testclient import TestClient
from app.services import audio_coverage as module
from test_review import completed, edit
from test_uploads import ADMIN, OTHER, OWNER, setup


def pcm(amplitude=4000, seconds=2):
    return array("h", [int(amplitude * math.sin(2 * math.pi * 440 * i / module.RATE)) for i in range(int(module.RATE * seconds))]).tobytes()


def tone_bytes(amplitude=4000):
    data = io.BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(module.RATE)
        audio.writeframes(pcm(amplitude))
    return data.getvalue()


def ready(setup, monkeypatch, amplitude=4000):
    import test_cloudflare_runs
    monkeypatch.setattr(test_cloudflare_runs, "wav_bytes", lambda _seconds: tone_bytes(amplitude))
    return completed(setup, monkeypatch)


def segment(a, b, text="합성"):
    return {"start_ms": a, "end_ms": b, "text": text}


def test_rms_threshold_silence_and_short_pause_merging():
    assert module.sound_intervals(io.BytesIO(pcm(0)), -35) == ([], 2000)
    assert module.sound_intervals(io.BytesIO(pcm(400)), -35)[0] == []
    assert module.sound_intervals(io.BytesIO(pcm(400)), -45)[0] == [[0, 2000]]
    short = pcm(seconds=0.4) + pcm(0, 0.2) + pcm(seconds=0.4)
    assert module.sound_intervals(io.BytesIO(short), -35)[0] == [[0, 1000]]
    long = pcm(seconds=0.4) + pcm(0, 0.4) + pcm(seconds=0.4)
    assert module.sound_intervals(io.BytesIO(long), -35)[0] == [[0, 400], [800, 1200]]


def test_gaps_union_clipping_unknown_empty_and_minimum_duration():
    gaps, unknown, empty = module.uncovered([[0, 5000]], [segment(300, 700), segment(600, 1100), segment(1400, 2000),
        segment(None, None), segment(2100, 3000, "  "), segment(4500, 8000)], 5000)
    assert gaps == [{"start_ms": 0, "end_ms": 300}, {"start_ms": 1100, "end_ms": 1400}, {"start_ms": 2000, "end_ms": 4500}]
    assert (unknown, empty) == (1, 1)
    assert module.uncovered([[0, 299]], [], 5000)[0] == []
    assert module.uncovered([[0, 1000], [2000, 3000]], [segment(0, 5000)], 3000)[0] == []


def test_real_decoder_cache_and_saved_timing_reprojection_without_writes(setup, monkeypatch):
    client, app, path, settings, job, run = ready(setup, monkeypatch)
    before = client.get(path, headers=OWNER).json()
    raw = app.state.transcription.folder(job["id"], run["id"]) / "cloudflare.json"
    original = app.state.jobs.storage.folder(job["id"]) / "original.audio"
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in [raw, original]]
    response = client.post(path + "/coverage", headers=OWNER, json={})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["method"] == "rms_sound_intervals" and report["source_sha256"] == job["sha256"]
    assert report["candidates"] == [{"start_ms": 1000, "end_ms": 2000}]
    assert report["candidate_duration_ms"] == 1000 and report["candidate_count"] == 1
    assert client.get(path, headers=OWNER).json() == before
    assert client.get(path + "/history", headers=OWNER).json()["items"] == []
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in [raw, original]] == hashes
    def no_decode(*_args, **_kwargs): raise AssertionError("valid cache must be reused")
    monkeypatch.setattr(module.subprocess, "run", no_decode)
    assert client.post(path + "/coverage", headers=OWNER, json={}).json() == report
    s = before["segments"][0]
    saved = edit(client, path, s, text=s["text"], speaker=s["speaker"], status=s["status"], timing={"start_ms": 0, "end_ms": 2000})[0]
    assert saved.status_code == 200
    current = client.post(path + "/coverage", headers=OWNER, json={}).json()
    assert current["candidates"] == [] and current["segment_revisions"][s["id"]] == 2
    assert TestClient(create_app(settings)).post(path + "/coverage", headers=OWNER, json={}).json() == current
    assert len(client.get(path + "/history", headers=OWNER).json()["items"]) == 1
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["external_asr_calls"] == 1


def test_sensitivity_and_invalid_cache_rebuild(setup, monkeypatch):
    client, app, path, _, job, _ = ready(setup, monkeypatch, amplitude=400)
    assert client.post(path + "/coverage", headers=OWNER, json={}).json()["candidates"] == []
    response = client.post(path + "/coverage", headers=OWNER, json={"threshold_db": -45})
    assert response.json()["candidate_count"] == 1
    cache = app.state.jobs.storage.folder(job["id"]) / "sound-v1-45.json"
    data = json.loads(cache.read_text()); data["intervals"] = [[-1, 2000]]; cache.write_text(json.dumps(data))
    assert client.post(path + "/coverage", headers=OWNER, json={"threshold_db": -45}).json() == response.json()
    assert not list(cache.parent.glob("*.coverage.pcm"))


@pytest.mark.parametrize("failure,code", [("timeout", 422), ("missing", 422), ("busy", 429), ("hash", 409), ("space", 507)])
def test_failures_are_bounded_and_leave_original_available(setup, monkeypatch, failure, code):
    client, app, path, _, job, _ = ready(setup, monkeypatch)
    if failure == "hash":
        (app.state.jobs.storage.folder(job["id"]) / "original.audio").write_bytes(b"changed")
    elif failure == "busy": assert module._generation.acquire(blocking=False)
    elif failure == "space": app.state.jobs.settings.upload_disk_limit_bytes = 1
    else:
        def fail(*_args, **_kwargs):
            if failure == "timeout": raise subprocess.TimeoutExpired("ffmpeg", 45)
            raise FileNotFoundError("ffmpeg")
        monkeypatch.setattr(module.subprocess, "run", fail)
    try:
        assert client.post(path + "/coverage", headers=OWNER, json={}).status_code == code
    finally:
        if failure == "busy": module._generation.release()
    assert not list(app.state.jobs.storage.root.rglob("*.coverage.pcm"))
    assert client.get(path + "/history", headers=OWNER).json()["items"] == []


def test_authorization_and_payload_validation_precede_cache_access(setup, monkeypatch):
    client, app, path, _, _, _ = ready(setup, monkeypatch)
    assert client.post(path + "/coverage", headers=OWNER, json={}).status_code == 200
    assert client.post(path + "/coverage", json={}).status_code == 401
    for headers in [OTHER, ADMIN]:
        assert client.post(path + "/coverage", headers=headers, json={}).status_code == 404
    for value in [-100, 0, "../../private", True]:
        assert client.post(path + "/coverage", headers=OWNER, json={"threshold_db": value}).status_code == 422
    assert client.post(path + "/coverage", headers=OWNER, json={"path": "private"}).status_code == 422


def test_even_cached_audio_is_checked_for_original_corruption(setup, monkeypatch):
    client, app, path, _, job, _ = ready(setup, monkeypatch)
    assert client.post(path + "/coverage", headers=OWNER, json={}).status_code == 200
    source = app.state.jobs.storage.folder(job["id"]) / "original.audio"
    content = bytearray(source.read_bytes()); content[-1] ^= 1; source.write_bytes(content)
    assert client.post(path + "/coverage", headers=OWNER, json={}).status_code == 409
