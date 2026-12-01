import hashlib
import io
import json
import subprocess
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import create_app
from app.services import speech_activity as module
from test_uploads import OWNER, OTHER, ADMIN, setup, wav_bytes
from test_cloudflare_runs import prepare
from test_review import completed, edit


class Decisions:
    def __init__(self, values): self.values=iter(values);self.sizes=[]
    def is_speech(self, frame, rate): self.sizes.append((len(frame),rate));return next(self.values)


def frames(values,tail=0):
    detector=Decisions(values)
    result=module.speech_intervals(io.BytesIO(b'\0'*(module.FRAME_BYTES*(len(values)-(1 if tail else 0))+tail)),1,detector)
    return result,detector


def test_real_webrtc_silence_and_short_tail_are_bounded():
    result=module.speech_intervals(io.BytesIO(b'\0'*(module.RATE*2+32)),1)
    assert result['intervals']==[] and result['duration_ms']==1001 and result['positive_frames']==0
    assert result['frames']==34
    result,detector=frames([True]*5+[False]*10+[True]*5,tail=32)
    assert result['intervals']==[[0,250]]
    assert all(size==module.FRAME_BYTES and rate==16000 for size,rate in detector.sizes)


def test_smoothing_counts_only_positive_duration_merges_padding_and_clips():
    result,_=frames([False]*5+[True]*5+[False]*9+[True]*5+[False]*10)
    assert result['intervals']==[[50,820]] and result['classified_voiced_ms']==300
    short,_=frames([True]*4+[False]*10)
    assert short['intervals']==[] and short['positive_frames']==4
    with pytest.raises(ValueError): module.speech_intervals(io.BytesIO(b'x'),1,Decisions([False]))


def test_speech_analysis_deadline_and_interval_limits(monkeypatch):
    stamp=iter([0,31]);monkeypatch.setattr(module.time,'monotonic',lambda:next(stamp))
    with pytest.raises(ValueError): frames([True])


@pytest.mark.parametrize('intervals', [[],[[0,65000]],[[0,22000],[28000,58000],[62000,65000]]])
def test_boundary_plan_covers_original_with_bounded_overlap_and_explicit_forced_cuts(intervals):
    plan=module.boundary_plan(65000,intervals);pieces=plan['chunks']
    assert pieces[0]['start_ms']==0 and pieces[-1]['end_ms']==65000
    assert plan['preserves_full_recording'] and not plan['silence_removed'] and not plan['applied_to_asr']
    assert all(0<p['end_ms']-p['start_ms']<=30000 for p in pieces)
    assert all(b['start_ms']==a['end_ms']-200 for a,b in zip(pieces,pieces[1:]))
    assert len(pieces)<5
    if intervals==[[0,65000]]: assert plan['forced_boundary_count']>0
    if not intervals: assert plan['forced_boundary_count']==0


def test_bad_boundary_ranges_are_rejected_and_long_continuous_audio_is_bounded():
    for duration,intervals in [(0,[]),(7200001,[]),(1000,[[-1,20]]),(1000,[[20,100],[50,200]])]:
        with pytest.raises(ValueError): module.boundary_plan(duration,intervals)
    assert len(module.boundary_plan(7200000,[[0,7200000]])['chunks'])<300


def test_job_analysis_before_asr_real_decode_cache_restart_and_access(setup,monkeypatch):
    client,app,runs,settings,job=prepare(setup)
    endpoint=runs.removesuffix('/runs')+'/speech-analysis'
    before=app.state.jobs.repo.get(job['project_id'],job['id'])
    original=app.state.jobs.storage.folder(job['id'])/'original.audio';digest=hashlib.sha256(original.read_bytes()).hexdigest()
    result=client.post(endpoint,headers=OWNER,json={})
    assert result.status_code==200,result.text
    report=result.json()
    assert report['method']=='webrtc_vad' and report['engine']['version']=='2.0.14.post1'
    assert report['speech_interval_count']==0 and report['source_sha256']==digest
    assert report['segmentation']['preserves_full_recording'] and report['segmentation']['chunks'][0]['end_ms']==2000
    assert app.state.jobs.repo.get(job['project_id'],job['id'])==before and app.state.transcription.repo.list(job['project_id'],job['id'])==[]
    def no_decode(*a,**k): raise AssertionError('valid cache reused')
    monkeypatch.setattr(module.subprocess,'run',no_decode)
    assert TestClient(create_app(settings)).post(endpoint,headers=OWNER,json={}).json()==report
    for headers in (OTHER,ADMIN): assert client.post(endpoint,headers=headers,json={}).status_code==404
    assert client.post(endpoint,json={}).status_code==401
    assert hashlib.sha256(original.read_bytes()).hexdigest()==digest
    assert not list(original.parent.glob('*.vad.pcm'))


@pytest.mark.parametrize('body',[{'vad_mode':True},{'vad_mode':'1'},{'vad_mode':4},{'vad_mode':-1},{'vad_mode':1.5},{'text':'private'}])
def test_job_vad_input_validation(setup,body):
    client,app,runs,_,job=prepare(setup)
    assert client.post(runs.removesuffix('/runs')+'/speech-analysis',headers=OWNER,json=body).status_code==422
    assert not list(app.state.jobs.storage.folder(job['id']).glob('speech-webrtc*'))


def test_coverage_uses_full_vad_intervals_and_never_changes_review_source_or_state(setup,monkeypatch):
    client,app,path,_,job,run=completed(setup,monkeypatch)
    import webrtcvad
    monkeypatch.setattr(webrtcvad,'Vad',lambda mode:SimpleNamespace(is_speech=lambda frame,rate:True))
    before=client.get(path,headers=OWNER).json();history=client.get(path+'/history',headers=OWNER).json()
    records=app.state.review.repo.snapshot(run)
    response=client.post(path+'/coverage',headers=OWNER,json={'method':'webrtc_vad','vad_mode':2})
    assert response.status_code==200,response.text
    data=response.json()
    assert data['method']=='webrtc_vad' and data['speech_interval_count']==1 and data['threshold_db'] is None
    assert data['candidates']==[{'start_ms':1000,'end_ms':2000}]
    assert client.get(path,headers=OWNER).json()==before and client.get(path+'/history',headers=OWNER).json()==history
    assert app.state.review.repo.snapshot(run)==records
    assert app.state.transcription.repo.get(job['project_id'],job['id'],run['id'])['external_asr_calls']==1
    for outsider in (OTHER,ADMIN): assert client.post(path+'/coverage',headers=outsider,json={'method':'webrtc_vad'}).status_code==404


def test_cache_tampering_source_mismatch_and_missing_audio_fail_safely(setup):
    client,app,runs,_,job=prepare(setup)
    endpoint=runs.removesuffix('/runs')+'/speech-analysis'
    first=client.post(endpoint,headers=OWNER,json={}).json()
    folder=app.state.jobs.storage.folder(job['id']);cache=folder/'speech-webrtc-v1-1.json'
    data=json.loads(cache.read_text());data['intervals']=[[-1,2000]];cache.write_text(json.dumps(data))
    assert client.post(endpoint,headers=OWNER,json={}).json()==first
    (folder/'original.audio').write_bytes(b'changed')
    assert client.post(endpoint,headers=OWNER,json={}).status_code==409
    (folder/'original.audio').unlink()
    assert client.post(endpoint,headers=OWNER,json={}).status_code==404


@pytest.mark.parametrize('case,status',[('decoder',422),('timeout',504),('disk',507),('busy',429),('missing',503)])
def test_failures_release_slots_remove_pcm_and_do_not_fall_back_to_rms(setup,monkeypatch,case,status):
    client,app,runs,_,job=prepare(setup);endpoint=runs.removesuffix('/runs')+'/speech-analysis'
    if case in ('decoder','timeout'):
        def fail(*a,**k): raise subprocess.TimeoutExpired('decoder',45) if case=='timeout' else subprocess.CalledProcessError(1,'decoder')
        monkeypatch.setattr(module.subprocess,'run',fail)
    elif case=='disk':
        def disk(*a): raise HTTPException(507,'space')
        monkeypatch.setattr(app.state.jobs.storage,'check_space',disk)
    elif case=='missing':
        def unavailable(): raise HTTPException(503,'package missing')
        monkeypatch.setattr(module,'engine_info',unavailable)
    else: assert module._generation.acquire(blocking=False)
    try:
        response=client.post(endpoint,headers=OWNER,json={});assert response.status_code==status,response.text
        assert not list(app.state.jobs.storage.folder(job['id']).glob('*.vad.pcm'))
        if case=='timeout': assert response.headers['retry-after']=='2'
    finally:
        if case=='busy': module._generation.release()
    assert module._generation.acquire(blocking=False);module._generation.release()
