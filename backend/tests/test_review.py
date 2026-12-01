import csv
import hashlib
import io
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.contracts import normalize
from test_cloudflare_runs import TEXT, fake, prepare, process_runs, submit
from test_uploads import ADMIN, OTHER, OWNER, setup


def completed(setup, monkeypatch, caller=fake):
    client, app, path, settings, job = prepare(setup)
    monkeypatch.setattr(app.state.transcription.live, "call", caller)
    response = submit(client, path)[0]
    assert response.status_code == 202, response.text
    run = response.json()
    process_runs(app)
    return client, app, f"{path}/{run['id']}/transcript", settings, job, run


def edit(client, path, segment, **extra):
    payload = {"request_id": str(uuid4()), "revision": segment["revision"], "text": "  어, 아니야. 3.0 kg · 5 m/s, 그대로야.  ",
               "speaker": "연구 화자", "status": "REVIEWED", **extra}
    return client.patch(f"{path}/segments/{segment['id']}", headers=OWNER, json=payload), payload


def test_original_projection_has_no_writes_or_fake_agreement(setup, monkeypatch):
    client, app, path, _, _, run = completed(setup, monkeypatch)
    response = client.get(path, headers=OWNER)
    assert response.status_code == 200
    transcript = response.json()
    s = transcript["segments"][0]
    assert transcript["mode"] == "live" and transcript["writable"] is True
    assert transcript["audio"]["format"] == "wav" and transcript["audio"]["duration_seconds"] == 2
    assert transcript["run_id"] == run["id"] and s["text"] == s["original_text"] == TEXT
    assert s["agreement"] == "SINGLE_PROVIDER" and s["speaker"] == "화자 미지정"
    assert s["status"] == "NEEDS_REVIEW" and s["reviewed_by"] is None
    assert app.state.review.repo.segments(run) == {}
    assert client.get(path + "/history", headers=OWNER).json()["items"] == []


def test_original_audio_full_and_range_remain_authenticated(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    audio_path=path.split("/runs/")[0]+"/audio"
    response=client.get(audio_path, headers=OWNER)
    transcript=client.get(path, headers=OWNER).json()
    assert response.headers["content-type"] == "audio/wav"
    assert hashlib.sha256(response.content).hexdigest() == transcript["source"]["source_sha256"]
    assert len(response.content) == transcript["audio"]["size_bytes"]
    piece=client.get(audio_path, headers={**OWNER,"Range":"bytes=0-43"})
    assert piece.status_code == 206 and piece.content == response.content[:44]
    assert piece.headers["cache-control"] == "no-store"
    assert client.get(audio_path,headers={"Range":"bytes=0-43"}).status_code == 401
    for outsider in (OTHER,ADMIN):
        assert client.get(audio_path,headers={**outsider,"Range":"bytes=0-43"}).status_code == 404


def test_save_audit_immutable_raw_idempotency_conflicts_and_restart(setup, monkeypatch):
    client, app, path, settings, job, run = completed(setup, monkeypatch)
    raw_file = app.state.transcription.folder(job["id"], run["id"]) / "cloudflare.json"
    raw_hash = hashlib.sha256(raw_file.read_bytes()).hexdigest()
    segment = client.get(path, headers=OWNER).json()["segments"][0]
    response, payload = edit(client, path, segment)
    assert response.status_code == 200
    saved = response.json()
    assert saved["revision"] == 2 and saved["text"] == payload["text"]
    assert saved["reviewed_by"] == saved["modified_by"] == "local-researcher"
    assert saved["original_text"] == TEXT and saved["start_ms"] == segment["start_ms"]
    assert client.patch(f"{path}/segments/{segment['id']}", headers=OWNER, json=payload).json() == saved
    assert edit(client, path, segment)[0].status_code == 409
    assert edit(client, path, saved, request_id=payload["request_id"], text="different")[0].status_code == 409
    restarted = TestClient(create_app(settings))
    assert restarted.get(path, headers=OWNER).json()["segments"][0] == saved
    history = restarted.get(path + "/history", headers=OWNER).json()["items"]
    assert len(history) == 1 and history[0]["before"]["text"] == TEXT
    assert history[0]["after"] == saved and "fingerprint" not in history[0]
    assert hashlib.sha256(raw_file.read_bytes()).hexdigest() == raw_hash
    assert app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])["external_asr_calls"] == 1


def test_exports_saved_values_formula_safety_and_json_provenance(setup, monkeypatch):
    client, _, path, _, _, run = completed(setup, monkeypatch)
    transcript = client.get(path, headers=OWNER).json()
    response, _ = edit(client, path, transcript["segments"][0], text=" =SUM(1,2)\n어, 아니야. 3 kg", speaker="+화자")
    assert response.status_code == 200
    txt = client.get(path + "/export?format=txt", headers=OWNER)
    assert "LIVE" in txt.text and "MOCK" not in txt.text and " =SUM(1,2)\n어, 아니야. 3 kg" in txt.text
    csv_response = client.get(path + "/export?format=csv", headers=OWNER)
    rows = list(csv.DictReader(io.StringIO(csv_response.text.lstrip("\ufeff"))))
    assert rows[0]["transcript"].startswith("' =") and rows[0]["speaker"].startswith("'+")
    assert rows[0]["mode"] == "live" and rows[0]["original_transcript"] == TEXT and rows[0]["run_id"] == run["id"]
    exported = client.get(path + "/export?format=json", headers=OWNER)
    data = exported.json()
    assert data["source"]["result_sha256"] == transcript["source"]["result_sha256"]
    assert data["export_scope"] == "server_saved" and len(data["edits"]) == 1 and data["history_truncated"] is False
    assert "writable" not in data and data["segments"][0]["original_text"] == TEXT
    assert "sciencetalk-" + run["id"] in exported.headers["content-disposition"]
    assert exported.headers["cache-control"] == "no-store"
    assert client.get(path + "/export?format=html", headers=OWNER).status_code == 422


def test_shared_read_only_admin_no_bypass_and_revocation(setup, monkeypatch):
    client, _, path, _, job, _ = completed(setup, monkeypatch)
    segment = client.get(path, headers=OWNER).json()["segments"][0]
    assert client.get(path).status_code == 401
    for headers in (OTHER, ADMIN):
        assert client.get(path, headers=headers).status_code == 404
        assert client.get(path + "/export", headers=headers).status_code == 404
    profile = client.get("/api/v1/me", headers=OTHER).json()
    pid = job["project_id"]
    shared = client.post(f"/api/v1/projects/{pid}/collaborators", headers=OWNER, json={"email": profile["email"], "revision": 1})
    assert shared.status_code == 200
    assert client.get(path, headers=OTHER).json()["writable"] is False
    assert client.get(path + "/export?format=json", headers=OTHER).status_code == 200
    payload = {"request_id": str(uuid4()), "revision": 1, "text": "forged", "speaker": "화자", "status": "REVIEWED"}
    assert client.patch(f"{path}/segments/{segment['id']}", headers=OTHER, json=payload).status_code == 404
    assert client.request("DELETE", f"/api/v1/projects/{pid}/collaborators/{profile['uid']}", headers=OWNER, json={"revision": shared.json()["revision"]}).status_code == 200
    assert client.get(path + "/history", headers=OTHER).status_code == 404


@pytest.mark.parametrize("field,value", [("original_text", "changed"), ("start_ms", 0), ("reviewed_by", "forged"), ("text", "x" * 5001), ("speaker", " "), ("status", "AGREED")])
def test_edit_constraints(setup, monkeypatch, field, value):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    segment = client.get(path, headers=OWNER).json()["segments"][0]
    assert edit(client, path, segment, **{field: value})[0].status_code == 422


def test_noop_review_reversal_and_history_pagination(setup, monkeypatch):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    s = client.get(path, headers=OWNER).json()["segments"][0]
    same = edit(client, path, s, text=s["text"], speaker=s["speaker"], status=s["status"])[0]
    assert same.json()["revision"] == 1
    assert client.get(path + "/history", headers=OWNER).json()["items"] == []
    first = edit(client, path, s)[0].json()
    second = edit(client, path, first, status="NEEDS_REVIEW")[0].json()
    assert second["reviewed_by"] is None and second["revision"] == 3
    history = client.get(path + "/history?limit=1", headers=OWNER).json()
    assert len(history["items"]) == 1 and history["next_offset"] == 1
    assert client.get(path + "/history?limit=1&offset=1", headers=OWNER).json()["next_offset"] is None


def test_unknown_times_empty_result_and_tampered_original(setup, monkeypatch):
    def unknown(_):
        raw = {"success": True, "result": {"text": TEXT, "segments": [{"text": TEXT, "start": 100, "end": 101}]}}
        return raw, normalize("cloudflare", "test", raw)
    client, app, path, _, job, run = completed(setup, monkeypatch, unknown)
    assert client.get(path, headers=OWNER).json()["segments"][0]["start_ms"] is None
    assert "시간 미상" in client.get(path + "/export?format=txt", headers=OWNER).text
    rows = list(csv.DictReader(io.StringIO(client.get(path + "/export?format=csv", headers=OWNER).text.lstrip("\ufeff"))))
    assert rows[0]["start_time"] == rows[0]["end_time"] == ""
    original = app.state.transcription.folder(job["id"], run["id"]) / "cloudflare.json"
    original.write_text("{}", encoding="utf-8")
    assert client.get(path, headers=OWNER).status_code == 409
    assert client.get(path + "/export", headers=OWNER).status_code == 409


def test_mock_source_and_archived_write_rejected(setup, monkeypatch):
    client, app, path, _, job, run = completed(setup, monkeypatch)
    s = client.get(path, headers=OWNER).json()["segments"][0]
    assert client.request("DELETE", f"/api/v1/projects/{job['project_id']}", headers=OWNER, json={"revision": 1}).status_code == 200
    assert client.get(path, headers=OWNER).json()["writable"] is False
    assert edit(client, path, s)[0].status_code == 409
    stored = app.state.transcription.repo.get(job["project_id"], job["id"], run["id"])
    app.state.transcription.repo.update(stored, mode="mock")
    assert client.get(path, headers=OWNER).status_code == 409

@pytest.mark.parametrize('timing', [
    {'start_ms':1000,'end_ms':500}, {'start_ms':-1,'end_ms':1000}, {'start_ms':0,'end_ms':3000},
    {'start_ms':0,'end_ms':None}, {'start_ms':0.1,'end_ms':1000}, {'start_ms':True,'end_ms':1000},
])
def test_timing_rejects_invalid_or_outside_original(setup, monkeypatch, timing):
    client, _, path, _, _, _ = completed(setup, monkeypatch)
    segment=client.get(path,headers=OWNER).json()['segments'][0]
    assert edit(client,path,segment,timing=timing)[0].status_code == 422
    assert client.get(path+'/history',headers=OWNER).json()['items'] == []


def test_timing_overlay_audit_restart_and_original_export(setup, monkeypatch):
    client, app, path, settings, job, run = completed(setup, monkeypatch)
    original=client.get(path,headers=OWNER).json()['segments'][0]
    source=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json'
    before=source.read_bytes()
    saved,payload=edit(client,path,original,timing={'start_ms':100,'end_ms':900})
    assert saved.status_code == 200
    changed=saved.json()
    assert changed['timestamp_source'] == 'researcher'
    assert changed['start_ms'] == 100 and changed['end_ms'] == 900
    assert changed['original_start_ms'] == original['start_ms']
    assert changed['original_end_ms'] == original['end_ms']
    assert client.patch(f"{path}/segments/{original['id']}",headers=OWNER,json=payload).json() == changed
    restarted=TestClient(create_app(settings))
    assert restarted.get(path,headers=OWNER).json()['segments'][0] == changed
    event=restarted.get(path+'/history',headers=OWNER).json()['items'][0]
    assert event['before']['start_ms'] == original['start_ms'] and event['after']['start_ms'] == 100
    rows=list(csv.DictReader(io.StringIO(restarted.get(path+'/export?format=csv',headers=OWNER).text.lstrip('\ufeff'))))
    assert rows[0]['start_time'] == '0.1' and float(rows[0]['original_start_time']) == original['start_ms']/1000
    no_time,_=edit(client,path,changed,timing={'start_ms':None,'end_ms':None})
    assert no_time.status_code == 200 and no_time.json()['start_ms'] is None
    assert no_time.json()['timestamp_source'] == 'unknown'
    assert no_time.json()['original_start_ms'] == original['start_ms']
    text_only,_=edit(client,path,no_time.json(),text='어, 그대로야.')
    assert text_only.json()['start_ms'] is None
    assert source.read_bytes() == before
