from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import zipfile
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_uploads import OWNER, OTHER, ADMIN, setup
from test_review import completed, edit


def prepare(setup, monkeypatch):
    client, app, review, settings, job, run = completed(setup, monkeypatch)
    for segment in client.get(review, headers=OWNER).json()['segments']:
        response, _ = edit(client, review, segment, text='=합성 검토문')
        assert response.status_code == 200, response.text
    transcript = client.get(review, headers=OWNER).json()
    path = review.removesuffix('/transcript')+'/snapshots'
    body = {'request_id':str(uuid4()), 'label':'합성 확정본', 'result_sha256':transcript['source']['result_sha256'],
            'structure_revision':transcript['structure_revision'], 'segment_revisions':{s['id']:s['revision'] for s in transcript['segments']}}
    return client, app, path, body, review, settings, job, run


def create(client, path, body):
    result = client.post(path, headers=OWNER, json=body)
    assert result.status_code == 201, result.text
    assert result.json()['state'] == 'READY'
    return result.json()


def test_freeze_restart_history_export_and_live_source_independence(setup, monkeypatch):
    client, app, path, body, review, settings, job, run = prepare(setup, monkeypatch)
    records = deepcopy(app.state.review.repo.snapshot(run))
    raw = app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json'
    original = raw.read_bytes(); row = create(client,path,body); base = path+'/'+row['id']
    frozen = client.get(base,headers=OWNER).json()
    assert frozen['transcript']['writable'] is False
    assert frozen['transcript']['snapshot']['id']==row['id']
    assert frozen['transcript']['segments'][0]['text']=='=합성 검토문'
    assert app.state.review.repo.snapshot(run)==records and raw.read_bytes()==original
    txt=client.get(base+'/export?format=txt',headers=OWNER); assert '검토 완료 보존본' in txt.text
    csv=client.get(base+'/export?format=csv',headers=OWNER); assert 'snapshot_id' in csv.text and "'=합성 검토문" in csv.text
    with zipfile.ZipFile(io.BytesIO(client.get(base+'/export?format=zip',headers=OWNER).content)) as bundle:
        assert set(bundle.namelist())=={'manifest.json','transcript.json','history.json'}
        assert hashlib.sha256(bundle.read('transcript.json')).hexdigest()==row['transcript_sha256']
        assert hashlib.sha256(bundle.read('history.json')).hexdigest()==row['history_sha256']
        assert json.loads(bundle.read('history.json'))['events']
    assert edit(client,review,client.get(review,headers=OWNER).json()['segments'][0],text='후속 수정')[0].status_code==200
    restarted=TestClient(create_app(settings))
    assert restarted.post(path,headers=OWNER,json=body).json()==row
    assert restarted.get(base,headers=OWNER).json()==frozen
    offline=raw.with_suffix('.offline'); raw.rename(offline)
    try:
        assert restarted.get(review,headers=OWNER).status_code==404
        assert restarted.get(path,headers=OWNER).json()['items'][0]['id']==row['id']
        assert restarted.get(base,headers=OWNER).json()==frozen
        assert restarted.get(base+'/history',headers=OWNER).json()['total']==row['history_count']
        assert restarted.get(base+'/export?format=zip',headers=OWNER).status_code==200
        assert restarted.post(path,headers=OWNER,json=body).json()==row
    finally: offline.rename(raw)
    report=client.post(review.split('/runs/')[0]+'/retention/preview',headers=OWNER,json={'categories':['reviewed_transcript','edit_history']}).json()
    assert report['complete'] and not report['active_work']
    assert report['artifacts']['reviewed_transcript']['local_files']==report['artifacts']['edit_history']['local_files']==1


def test_unreviewed_stale_and_reused_id_rejected_without_source_mutation(setup,monkeypatch):
    client,app,path,body,review,_,_,run=prepare(setup,monkeypatch)
    assert client.post(path,headers=OWNER,json={**body,'structure_revision':1}).status_code==409
    assert client.post(path,headers=OWNER,json={**body,'segment_revisions':{'wrong':1}}).status_code==409
    segment=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,segment,status='NEEDS_REVIEW')[0].status_code==200
    body['segment_revisions'][segment['id']]+=1
    assert client.post(path,headers=OWNER,json=body).status_code==409
    assert client.get(path,headers=OWNER).json()['items']==[]
    segment=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,segment)[0].status_code==200
    body['segment_revisions'][segment['id']]+=1
    row=create(client,path,body)
    assert client.post(path,headers=OWNER,json={**body,'label':'다른 요청'}).status_code==409
    assert client.get(path+'/'+row['id'],headers=OWNER).status_code==200


@pytest.mark.parametrize('change',[{'result_sha256':'invalid'}, {'structure_revision':True}, {'segment_revisions':{'s':True}},
                                 {'segment_revisions':{}}, {'segment_revisions':{'../s':1}}, {'state':'READY'}])
def test_strict_inputs(setup,monkeypatch,change):
    client,_,path,body,*_=prepare(setup,monkeypatch)
    assert client.post(path,headers=OWNER,json={**body,**change}).status_code==422


def test_no_admin_bypass_sharing_revocation_and_tamper_detection(setup,monkeypatch):
    client,app,path,body,_,_,job,_=prepare(setup,monkeypatch)
    row=create(client,path,body); base=path+'/'+row['id']
    for headers in (OTHER,ADMIN):
        assert client.get(path,headers=headers).status_code==404
        assert client.get(base,headers=headers).status_code==404
        assert client.post(path,headers=headers,json=body).status_code==404
    assert client.get(base).status_code==401
    file=app.state.snapshots.folder(job['id'],row['id'])/'transcript.json'; original=file.read_bytes()
    file.write_bytes(original.replace(b'live',b'evil',1))
    assert client.get(base,headers=OWNER).status_code==409
    file.write_bytes(original)
    with app.state.repo.lock:
        data=app.state.repo.read();data['users']['local-researcher']['approved']=False;app.state.repo.write(data)
    assert client.get(base,headers=OWNER).status_code==403


@pytest.mark.parametrize('change_source',[False,True])
def test_partial_write_resume_or_cancel_never_overwrites_artifacts(setup,monkeypatch,change_source):
    client,app,path,body,review,settings,job,run=prepare(setup,monkeypatch)
    write=app.state.snapshots.write_file
    def interrupted(target,data):
        if target.name=='history.json': raise OSError('synthetic interruption')
        return write(target,data)
    monkeypatch.setattr(app.state.snapshots,'write_file',interrupted)
    assert client.post(path,headers=OWNER,json=body).status_code==503
    row=client.get(path,headers=OWNER).json()['items'][0];assert row['state']=='PREPARING'
    final=app.state.snapshots.folder(job['id'],row['id'])/'transcript.json';saved=final.read_bytes()
    impact=client.post(review.split('/runs/')[0]+'/retention/preview',headers=OWNER,json={'categories':['temporary_audio']}).json()
    assert impact['active_work'] and impact['artifacts']['temporary_audio']['local_files']>=1
    restarted=TestClient(create_app(settings));base=path+'/'+row['id']
    if change_source:
        edit(client,review,client.get(review,headers=OWNER).json()['segments'][0],text='수정')
        assert restarted.post(base+'/resume',headers=OWNER).status_code==409
        assert final.read_bytes()==saved
        cancelled=restarted.post(base+'/cancel',headers=OWNER,json={'expected_revision':1})
        assert cancelled.status_code==200 and cancelled.json()['state']=='CANCELLED'
        assert restarted.post(base+'/cancel',headers=OWNER,json={'expected_revision':1}).json()==cancelled.json()
        assert restarted.post(base+'/resume',headers=OWNER).status_code==409
    else:
        assert restarted.post(base+'/resume',headers=OWNER).json()['state']=='READY'
        assert final.read_bytes()==saved
        assert restarted.post(base+'/cancel',headers=OWNER,json={'expected_revision':2}).status_code==409


def test_complete_files_can_finalize_after_crash_without_raw_asr(setup,monkeypatch):
    client,app,path,body,_,settings,job,run=prepare(setup,monkeypatch)
    monkeypatch.setattr(app.state.snapshots,'state_change',lambda *args,**kwargs: (_ for _ in ()).throw(OSError('crash')))
    assert client.post(path,headers=OWNER,json=body).status_code==503
    row=client.get(path,headers=OWNER).json()['items'][0]
    raw=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json';offline=raw.with_suffix('.offline');raw.rename(offline)
    try:
        resumed=TestClient(create_app(settings)).post(path+'/'+row['id']+'/resume',headers=OWNER)
        assert resumed.status_code==200 and resumed.json()['state']=='READY'
    finally:offline.rename(raw)


def test_missing_history_refuses_partial_archive_and_parallel_replay_is_single(setup,monkeypatch):
    client,app,path,body,_,_,_,run=prepare(setup,monkeypatch)
    with app.state.repo.lock:
        data=app.state.repo.read();records=data['reviews'][f"{run['project_id']}:{run['job_id']}:{run['id']}"]
        events=deepcopy(records['edits']); records['edits']={};app.state.repo.write(data)
    assert client.post(path,headers=OWNER,json=body).status_code==409
    with app.state.repo.lock:
        data=app.state.repo.read();data['reviews'][f"{run['project_id']}:{run['job_id']}:{run['id']}"]['edits']=events;app.state.repo.write(data)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows=list(pool.map(lambda _:client.post(path,headers=OWNER,json=body),range(2)))
    assert any(r.status_code==201 for r in rows) and all(r.status_code in {201,409} for r in rows),[r.text for r in rows]
    winner=next(r.json() for r in rows if r.status_code==201)
    assert client.post(path,headers=OWNER,json=body).json()==winner
    assert len(client.get(path,headers=OWNER).json()['items'])==1


def test_structure_undo_redo_history_is_complete_in_frozen_bundle(setup,monkeypatch):
    from test_review_structure import split_payload
    client,app,path,body,review,_,_,_=prepare(setup,monkeypatch)
    source=client.get(review,headers=OWNER).json()
    result=client.post(review+'/split',headers=OWNER,json=split_payload(source,text_offset=3)).json()['transcript']
    undo=client.post(review+'/undo',headers=OWNER,json={'request_id':str(uuid4()),'structure_revision':result['structure_revision'],'target_event_id':result['structure_undo']['event_id']})
    assert undo.status_code==200,undo.text
    undone=undo.json()['transcript']
    redo=client.post(review+'/redo',headers=OWNER,json={'request_id':str(uuid4()),'structure_revision':undone['structure_revision'],'target_event_id':undone['structure_redo']['event_id']})
    assert redo.status_code==200,redo.text
    for s in redo.json()['transcript']['segments']: assert edit(client,review,s)[0].status_code==200
    current=client.get(review,headers=OWNER).json()
    body.update(structure_revision=current['structure_revision'],segment_revisions={s['id']:s['revision'] for s in current['segments']})
    row=create(client,path,body)
    history=client.get(path+'/'+row['id']+'/history',headers=OWNER).json()
    assert {e.get('operation') for e in history['items']}=={None,'SPLIT','UNDO','REDO'}
