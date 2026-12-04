"""A synthetic upload -> three providers -> saved review -> preserved export story."""
import csv
import hashlib
import io
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from test_uploads import OWNER, OTHER, ADMIN, create, put, process, setup, wav_bytes
from test_transcription import run_all
from test_review import edit


def demo(setup, monkeypatch):
    client, app, jobs, settings = setup
    def forbidden(*args, **kwargs):
        pytest.fail('Demo must never call external ASR')
    monkeypatch.setattr(app.state.transcription.live, 'call', forbidden)
    audio = wav_bytes(36)
    response, upload = create(client, jobs, audio, 'demo-guide.wav')
    job = response.json()
    assert put(client, jobs, job, audio).status_code == 200
    assert client.post(f"{jobs}/{job['id']}/complete", headers=OWNER).status_code == 202
    process(app)
    assert client.get(f"{jobs}/{job['id']}", headers=OWNER).json()['status'] == 'READY'
    runs = f"{jobs}/{job['id']}/runs"
    request = {'request_id': str(uuid4()), 'scenario': 'disagreement'}
    run = client.post(runs, headers=OWNER, json=request).json()
    run_all(app)
    return client, app, runs, settings, job, run, upload, request, audio


def test_upload_compare_edit_reopen_and_export_preserve_mock_provenance(setup, monkeypatch):
    client, app, runs, settings, job, run, upload, request, audio = demo(setup, monkeypatch)
    base = f"{runs}/{run['id']}"
    original = {p: (app.state.transcription.folder(job['id'], run['id']) / f'{p}.json').read_bytes()
                for p in ('cloudflare', 'google', 'openrouter')}
    comparison = client.post(base+'/comparison', headers=OWNER, json={}).json()
    assert comparison['mode'] == 'mock' and len(comparison['successful_providers']) == 3
    transcript = client.get(base+'/transcript', headers=OWNER).json()
    assert transcript['mode'] == 'mock' and transcript['writable']
    assert len(transcript['segments']) == 6
    assert all(s['timestamp_source'] == 'mock' and s['agreement'] == 'SINGLE_PROVIDER' for s in transcript['segments'])
    saved, payload = edit(client, base+'/transcript', transcript['segments'][0], text='=합성 자료 수정', speaker='+체험 화자')
    assert saved.status_code == 200, saved.text
    restarted = TestClient(create_app(settings))
    # Reopening uses the same job/run, never resets the review or provider response.
    assert restarted.post(runs.split('/jobs/')[0]+'/jobs', headers=OWNER, json=upload).json()['id'] == job['id']
    assert restarted.post(runs, headers=OWNER, json=request).json()['id'] == run['id']
    loaded = restarted.get(base+'/transcript', headers=OWNER).json()
    assert loaded['segments'][0] == saved.json()
    assert loaded['segments'][0]['original_text'] == transcript['segments'][0]['text']
    assert edit(restarted, base+'/transcript', transcript['segments'][0])[0].status_code == 409
    assert len(restarted.get(base+'/transcript/history', headers=OWNER).json()['items']) == 1
    for format in ('txt', 'csv', 'json'):
        response = restarted.get(base+f'/transcript/export?format={format}', headers=OWNER)
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        if format == 'txt': assert 'MOCK' in response.text and 'LIVE' not in response.text
        if format == 'json':
            assert response.json()['mode'] == 'mock'
            assert response.json()['source'] == loaded['source']
        if format == 'csv':
            row = next(csv.DictReader(io.StringIO(response.text.lstrip('\ufeff'))))
            assert row['mode'] == 'mock' and row['timestamp_source'] == 'mock'
            assert row['transcript'] == "'=합성 자료 수정" and row['speaker'] == "'+체험 화자"
            assert row['original_transcript'] == transcript['segments'][0]['text'] and row['run_id'] == run['id']
    assert restarted.get(runs.removesuffix('/runs')+'/audio', headers=OWNER).content == audio
    assert hashlib.sha256(audio).hexdigest() == loaded['source']['source_sha256']
    for provider, before in original.items():
        assert (app.state.transcription.folder(job['id'],run['id'])/f'{provider}.json').read_bytes() == before
    state = restarted.get(base, headers=OWNER).json()
    assert state['external_asr_calls'] == 0 and state['audio_processed'] is False


def test_mock_review_ownership_archive_and_mismatched_mode_blocked(setup, monkeypatch):
    client, app, runs, _, job, run, *_ = demo(setup, monkeypatch)
    path = f"{runs}/{run['id']}/transcript"
    segment = client.get(path, headers=OWNER).json()['segments'][0]
    for headers in (OTHER, ADMIN):
        assert client.get(path, headers=headers).status_code == 404
        assert client.patch(path+'/segments/'+segment['id'], headers=headers, json={
            'request_id':str(uuid4()), 'revision':1,'text':'forbidden','speaker':'none','status':'REVIEWED'}).status_code == 404
    assert client.request('DELETE', runs.split('/jobs/')[0], headers=OWNER, json={'revision':1}).status_code == 200
    assert client.get(path, headers=OWNER).json()['writable'] is False
    assert edit(client, path, segment)[0].status_code == 409
    current = app.state.transcription.repo.get(job['project_id'], job['id'], run['id'])
    app.state.transcription.repo.update(current, mode='live')
    assert client.get(path, headers=OWNER).status_code == 409


def test_mock_review_split_undo_redo_and_frozen_snapshot_remain_mock(setup, monkeypatch):
    from test_review_structure import split_payload
    client, _, runs, settings, _, run, *_ = demo(setup, monkeypatch)
    path = f"{runs}/{run['id']}/transcript"
    source = client.get(path, headers=OWNER).json()
    response = client.post(path+'/split', headers=OWNER, json=split_payload(source,text_offset=3))
    assert response.status_code == 200, response.text
    divided = response.json()['transcript']
    assert divided['mode'] == 'mock' and len(divided['segments']) == 7
    response = client.post(path+'/undo', headers=OWNER,json={'request_id':str(uuid4()),
        'structure_revision':divided['structure_revision'],'target_event_id':divided['structure_undo']['event_id']})
    assert response.status_code == 200, response.text
    restored = response.json()['transcript']
    assert len(restored['segments']) == 6
    response = client.post(path+'/redo', headers=OWNER,json={'request_id':str(uuid4()),
        'structure_revision':restored['structure_revision'],'target_event_id':restored['structure_redo']['event_id']})
    assert response.status_code == 200, response.text
    for segment in response.json()['transcript']['segments']:
        assert edit(client,path,segment,text=segment['text'])[0].status_code == 200
    final = client.get(path, headers=OWNER).json()
    snapshots = path.removesuffix('/transcript')+'/snapshots'
    payload = {'request_id':str(uuid4()),'label':'체험 보존본','result_sha256':final['source']['result_sha256'],
               'structure_revision':final['structure_revision'],'segment_revisions':{s['id']:s['revision'] for s in final['segments']}}
    response = client.post(snapshots, headers=OWNER,json=payload)
    assert response.status_code == 201, response.text
    base = snapshots+'/'+response.json()['id']
    restarted = TestClient(create_app(settings))
    assert restarted.get(base, headers=OWNER).json()['transcript']['mode'] == 'mock'
    txt = restarted.get(base+'/export?format=txt', headers=OWNER).text
    assert 'MOCK' in txt and '합성 전사문' in txt and '검토 완료 보존본' in txt


def test_mock_result_tampering_is_not_silently_accepted(setup, monkeypatch):
    client, app, runs, _, job, run, *_ = demo(setup, monkeypatch)
    path = app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json'
    path.write_bytes(path.read_bytes()+b' ')
    assert client.get(f"{runs}/{run['id']}/transcript", headers=OWNER).status_code == 409
