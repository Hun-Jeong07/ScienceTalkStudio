import copy
import hashlib
import json
import math
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import create_app
from app.services import asr_plan
from test_uploads import OWNER, OTHER, ADMIN, setup
from test_cloudflare_runs import prepare, submit, process_runs, fake


def vad(client, path, mode=1):
    base = path.removesuffix('/runs')
    assert client.post(base+'/speech-analysis', headers=OWNER, json={'vad_mode': mode}).status_code == 200
    response = client.get(base+f'/cloudflare-estimate?segmentation_strategy=webrtc_boundary&vad_mode={mode}', headers=OWNER)
    assert response.status_code == 200, response.text
    return response.json()


def selected(plan):
    return {'segmentation_strategy': 'webrtc_boundary', 'vad_mode': plan['vad_mode'], 'plan_sha256': plan['sha256']}


def test_vad_plan_actual_offline_dispatch_estimate_offsets_and_restart(setup, monkeypatch):
    client, app, path, settings, job = prepare(setup, 61)
    estimate = vad(client, path); plan = estimate['segmentation_plan']; chunks = plan['chunks']
    assert estimate['planned_calls'] == len(chunks) == 3
    seconds = sum(math.ceil((c['end_ms']-c['start_ms'])/1000) for c in chunks)
    assert seconds == estimate['rounded_audio_seconds'] > 61
    assert not app.state.transcription.repo.list(job['project_id'], job['id'])
    response, payload = submit(client, path, **selected(plan))
    assert response.status_code == 202, response.text
    run = response.json()
    assert run['segmentation_plan'] == plan
    # Accepted execution does not depend on mutable analysis caches or default settings.
    cache = app.state.jobs.storage.folder(job['id'])/'speech-webrtc-v1-1.json'
    cache.write_text('{}')
    restarted = create_app(settings); calls=[]
    def call(audio): calls.append(len(audio)); return fake(audio)
    monkeypatch.setattr(restarted.state.transcription.live, 'call', call)
    process_runs(restarted)
    recovered = TestClient(restarted)
    saved = recovered.get(path+'/'+run['id'], headers=OWNER).json()
    assert saved['status'] == 'SUCCEEDED' and saved['segmentation_plan'] == plan
    result = recovered.get(path+'/'+run['id']+'/results/cloudflare', headers=OWNER).json()
    assert result['plan_sha256'] == plan['sha256'] and result['segmentation_plan'] == plan
    assert [s['start_ms'] for s in result['transcript']['segments']] == [c['start_ms'] for c in chunks]
    assert len(result['raw']['chunks']) == len(calls) == 3
    assert result['transcript']['text'] == '\n'.join([fake(b'RIFF')[1].text]*3)
    assert app.state.operations.ledger_usage(__import__('datetime').datetime.now(__import__('datetime').timezone.utc).strftime('%Y-%m'))['day_seconds'] == seconds
    # Replay returns original frozen plan even when VAD cache no longer exists.
    cache.unlink()
    replay = recovered.post(path+'/cloudflare', headers=OWNER, json=payload)
    assert replay.status_code == 202 and replay.json()['segmentation_plan'] == plan
    process_runs(restarted); assert len(calls) == 3


def test_missing_stale_cache_source_mismatch_and_stale_digest_no_admission(setup):
    client, app, path, _, job = prepare(setup)
    base=path.removesuffix('/runs')
    assert client.get(base+'/cloudflare-estimate?segmentation_strategy=webrtc_boundary', headers=OWNER).status_code == 409
    plan = vad(client, path)['segmentation_plan']
    assert submit(client, path, **{**selected(plan), 'plan_sha256': 'f'*64})[0].status_code == 409
    cache=app.state.jobs.storage.folder(job['id'])/'speech-webrtc-v1-1.json'
    cached=json.loads(cache.read_text()); cached['mode']=2; cache.write_text(json.dumps(cached))
    assert submit(client, path, **selected(plan))[0].status_code == 409
    vad(client, path)
    (cache.parent/'original.audio').write_bytes(b'changed')
    assert submit(client, path, **selected(plan))[0].status_code == 409
    assert app.state.transcription.repo.list(job['project_id'],job['id']) == []
    assert not list(app.state.jobs.storage.root.glob('.cf-*.json'))


def test_idempotency_settings_and_all_overlapping_seconds_in_static_cap(setup):
    client, app, path, settings, _ = prepare(setup, 61)
    estimate=vad(client,path);plan=estimate['segmentation_plan']
    settings.cloudflare_daily_audio_seconds=61
    assert submit(client,path,**selected(plan))[0].status_code==413
    settings.cloudflare_daily_audio_seconds=7200
    response,payload=submit(client,path,**selected(plan));assert response.status_code==202
    for changed in ({'vad_mode':2},{'plan_sha256':'f'*64},{'segmentation_strategy':'fixed30','plan_sha256':None}):
        assert client.post(path+'/cloudflare',headers=OWNER,json={**payload,**changed}).status_code==409


@pytest.mark.parametrize('extra', [
    {'segmentation_strategy':'unknown'}, {'segmentation_strategy':'webrtc_boundary'},
    {'vad_mode':True}, {'vad_mode':'1'}, {'vad_mode':4}, {'vad_mode':0}, {'plan_sha256':'f'*64},
    {'segmentation_strategy':'webrtc_boundary','plan_sha256':'bad'},
])
def test_strict_plan_input(setup,extra):
    client,_,path,_,_=prepare(setup)
    assert submit(client,path,**extra)[0].status_code==422


@pytest.mark.parametrize('mutation', ['digest','gap','tail','long','order','bool'])
def test_saved_plan_corruption_fails_closed_before_dispatch(setup, monkeypatch, mutation):
    client,app,path,_,job=prepare(setup,61)
    plan=vad(client,path)['segmentation_plan'];run=submit(client,path,**selected(plan))[0].json()
    altered=copy.deepcopy(plan)
    if mutation=='digest': altered['source_sha256']='f'*64
    if mutation=='gap': altered['chunks'][1]['start_ms']+=1000
    if mutation=='tail': altered['chunks'][-1]['end_ms']-=100
    if mutation=='long': altered['chunks'][0]['end_ms']=40000
    if mutation=='order': altered['chunks'][0]['index']=1
    if mutation=='bool': altered['chunks'][0]['index']=False
    if mutation!='digest': altered['sha256']=asr_plan.digest(altered)
    with app.state.repo.lock:
        data=app.state.repo.read();data['transcription_runs'][job['project_id']][job['id']][run['id']]['segmentation_plan']=altered;app.state.repo.write(data)
    monkeypatch.setattr(app.state.transcription.live,'call',lambda _:pytest.fail('invalid plan must never dispatch'))
    process_runs(app)
    assert client.get(path+'/'+run['id'],headers=OWNER).json()['status']=='FAILED'
    assert not list(app.state.jobs.storage.root.glob('.cf-*.json'))


def test_vad_plan_permissions_and_local_limits(setup):
    client,app,path,settings,_=prepare(setup,61)
    plan=vad(client,path)['segmentation_plan']
    for headers in (OTHER,ADMIN):
        assert client.post(path+'/cloudflare',headers=headers,json={'request_id':str(uuid4()),'consent':'cloudflare_authorized_non_student',**selected(plan)}).status_code==404
    settings.cloudflare_daily_call_limit=2
    assert submit(client,path,**selected(plan))[0].status_code==413


def test_overlap_candidates_preserve_raw_repetitions_and_ignore_distant_text():
    def segment(id,start,end,text='아니 아니 3 kg'):
        return {'id':id,'start_ms':start,'end_ms':end,'text':text}
    chunks=[{'piece':{'start_ms':0,'end_ms':30000},'segments':[segment('a',29800,30000),segment('unrelated',0,100)]},
            {'piece':{'start_ms':29800,'end_ms':59800},'segments':[segment('b',29800,30000),segment('repeat',31000,32000)]}]
    original=copy.deepcopy(chunks);found=asr_plan.overlap_candidates(chunks)
    assert chunks==original and len(found)==1
    assert found[0]['left_segment_id']=='a' and found[0]['right_segment_id']=='b' and not found[0]['automatically_removed']
    chunks[1]['segments'][0]['text']='아니 3 kg'
    partial=asr_plan.overlap_candidates(chunks)
    assert len(partial)==1 and partial[0]['reason']=='verbatim_suffix_prefix'
    assert partial[0]['matched_text']=='아니 3 kg' and not partial[0]['automatically_removed']


def test_legacy_unplanned_run_keeps_fixed_offsets(setup,monkeypatch):
    client,app,path,_,job=prepare(setup,31)
    run,payload=submit(client,path);rid=run.json()['id']
    with app.state.repo.lock:
        data=app.state.repo.read();saved=data['transcription_runs'][job['project_id']][job['id']][rid]
        saved.pop('segmentation_plan');saved.pop('segmentation_request');app.state.repo.write(data)
    assert client.post(path+'/cloudflare',headers=OWNER,json=payload).status_code==202
    monkeypatch.setattr(app.state.transcription.live,'call',fake);process_runs(app)
    result=client.get(path+'/'+rid+'/results/cloudflare',headers=OWNER).json()
    assert [s['start_ms'] for s in result['transcript']['segments']]==[0,30000]


def test_saved_vad_chunk_recovery_uses_exact_frozen_piece_and_hash(setup,monkeypatch):
    client,app,path,settings,job=prepare(setup,61)
    plan=vad(client,path)['segmentation_plan'];run=submit(client,path,**selected(plan))[0].json()
    calls=[]
    def call(audio): calls.append(1);return fake(audio)
    monkeypatch.setattr(app.state.transcription.live,'call',call)
    progress=app.state.transcription.live.progress
    def interrupt(item,**changes):
        if changes.get('providers',{}).get('cloudflare',{}).get('completed_chunks')==1: raise RuntimeError('interruption after saved chunk')
        return progress(item,**changes)
    monkeypatch.setattr(app.state.transcription.live,'progress',interrupt)
    with pytest.raises(RuntimeError):process_runs(app)
    folder=app.state.transcription.folder(job['id'],run['id'])
    before=(folder/'chunk-0000.json').read_bytes()
    restarted=create_app(settings);monkeypatch.setattr(restarted.state.transcription.live,'call',call)
    process_runs(restarted)
    assert len(calls)==3 and (folder/'chunk-0000.json').read_bytes()==before
    assert client.get(path+'/'+run['id'],headers=OWNER).json()['status']=='SUCCEEDED'


def test_vad_plan_missing_after_admission_cannot_fall_back_to_fixed(setup,monkeypatch):
    client,app,path,_,job=prepare(setup)
    plan=vad(client,path)['segmentation_plan'];run=submit(client,path,**selected(plan))[0].json()
    with app.state.repo.lock:
        data=app.state.repo.read();data['transcription_runs'][job['project_id']][job['id']][run['id']]['segmentation_plan']=None;app.state.repo.write(data)
    monkeypatch.setattr(app.state.transcription.live,'call',lambda _:pytest.fail('must not send'))
    process_runs(app)
    saved=client.get(path+'/'+run['id'],headers=OWNER).json()
    assert saved['status']=='FAILED' and saved['error_code']=='ASR_PLAN_INVALID' and saved['external_asr_calls']==0
    rows=client.get('/api/v1/admin/operations/pages?kind=runs',headers=ADMIN).json()['items']
    assert next(row for row in rows if row['run_id']==run['id'])['error_code']=='ASR_PLAN_INVALID'
