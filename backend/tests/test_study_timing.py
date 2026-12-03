from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_review import completed
from test_uploads import OWNER, OTHER, ADMIN, setup


def prepare(setup,monkeypatch):
    client,app,review,settings,job,run=completed(setup,monkeypatch)
    clock=[1800000000.0];app.state.study.clock=lambda:clock[0]
    return client,app,review.removesuffix('/transcript')+'/study-sessions',clock,settings,job,run


def start(client,path,condition='assisted_review',request_id=None):
    body={'request_id':request_id or str(uuid4()),'condition':condition}
    return client.post(path,headers=OWNER,json=body),body


def command(client,path,row,action,**changes):
    body={'request_id':str(uuid4()),'expected_revision':row['revision'],'action':action,**changes}
    return client.post(path+'/'+row['id'],headers=OWNER,json=body),body


def test_read_only_listing_clock_pause_resume_finish_history_and_restart(setup,monkeypatch):
    client,app,path,clock,settings,job,run=prepare(setup,monkeypatch)
    original=deepcopy(app.state.repo.read());page=client.get(path,headers=OWNER).json()
    assert page['available_conditions']==['cloudflare','assisted_review'] and page['items']==[] and page['own_active'] is None
    assert app.state.repo.read()==original
    response,body=start(client,path);assert response.status_code==201,response.text
    row=response.json();assert row['active_ms']==0 and row['reference']['mode']=='live'
    assert app.state.repo.read()['users']==original['users']
    assert client.post(path,headers=OWNER,json=body).json()==row
    clock[0]+=30;beat,_=command(client,path,row,'heartbeat');assert beat.status_code==200,beat.text
    row=beat.json();assert row['active_ms']==30000
    clock[0]+=15;paused,pause_body=command(client,path,row,'pause');assert paused.status_code==200
    row=paused.json();assert row['active_ms']==45000 and row['state']=='PAUSED'
    clock[0]+=3600;resumed,_=command(client,path,row,'resume');row=resumed.json();assert row['active_ms']==45000
    clock[0]+=20;finished,_=command(client,path,row,'finish');row=finished.json()
    assert row['active_ms']==65000 and row['state']=='COMPLETED' and row['excluded_gap_ms']==0
    assert client.get('/api/v1/study-active',headers=OWNER).json()['active'] is None
    restarted=TestClient(create_app(settings));restarted.app.state.study.clock=lambda:clock[0]
    assert restarted.get(path,headers=OWNER).json()['items'][0]==row
    events=restarted.get(path+'/'+row['id']+'/history',headers=OWNER).json()['items']
    assert len(events)==5 and sum(e['credited_ms'] for e in events)==65000 and 'fingerprint' not in str(events)
    assert [e['after_revision'] for e in events]==[1,2,3,4,5]
    after=app.state.repo.read()
    for key in original: assert after[key]==original[key]
    assert restarted.post(path+'/'+row['id'],headers=OWNER,json=pause_body).json()==row


def test_long_gap_is_visible_without_get_write_and_never_counts_as_work(setup,monkeypatch):
    client,app,path,clock,_,_,_=prepare(setup,monkeypatch)
    row=start(client,path)[0].json();clock[0]+=20
    row=command(client,path,row,'heartbeat')[0].json();clock[0]+=600
    before=deepcopy(app.state.repo.read());page=client.get(path,headers=OWNER).json()
    assert page['items'][0]['needs_confirmation'] and app.state.repo.read()==before
    stale=command(client,path,row,'heartbeat')[0].json()
    assert stale['state']=='PAUSED' and stale['active_ms']==20000 and stale['excluded_gap_ms']==600000
    assert stale['interruption_count']==1 and client.get('/api/v1/study-active',headers=OWNER).json()['active'] is None
    row=command(client,path,stale,'resume')[0].json();clock[0]+=5
    assert command(client,path,row,'finish')[0].json()['active_ms']==25000


def test_global_single_measurement_and_explicit_own_pause_is_idempotent(setup,monkeypatch):
    client,app,path,clock,_,job,run=prepare(setup,monkeypatch)
    row=start(client,path)[0].json()
    assert start(client,path,'cloudflare')[0].status_code==409
    pause={'request_id':str(uuid4()),'expected_revision':1,'project_id':job['project_id'],'job_id':job['id'],'run_id':run['id'],'session_id':row['id']}
    clock[0]+=10;saved=client.post('/api/v1/study-active/pause',headers=OWNER,json=pause)
    assert saved.status_code==200,saved.text
    assert saved.json()['state']=='PAUSED' and saved.json()['active_ms']==10000
    assert start(client,path,'cloudflare')[0].status_code==201
    assert client.post('/api/v1/study-active/pause',headers=OWNER,json=pause).json()==saved.json()
    assert client.get('/api/v1/study-active',headers=OWNER).json()['active']['condition']=='cloudflare'
    assert command(client,path,saved.json(),'resume')[0].status_code==409


def test_exclusion_restore_reason_and_revision_conflicts(setup,monkeypatch):
    client,_,path,clock,*_=prepare(setup,monkeypatch)
    row=start(client,path)[0].json();clock[0]+=30
    finished=command(client,path,row,'finish')[0].json()
    assert command(client,path,row,'pause')[0].status_code==409
    assert command(client,path,finished,'exclude')[0].status_code==422
    excluded,body=command(client,path,finished,'exclude',reason='합성 잘못된 조건')
    assert excluded.status_code==200 and excluded.json()['active_ms']==30000 and excluded.json()['state']=='EXCLUDED'
    assert client.post(path+'/'+row['id'],headers=OWNER,json={**body,'reason':'다름'}).status_code==409
    included,_=command(client,path,excluded.json(),'include',reason='합성 재검토')
    assert included.status_code==200 and included.json()['state']=='COMPLETED' and included.json()['active_ms']==30000
    assert included.json()['finished_at']==finished['finished_at']


@pytest.mark.parametrize('condition',['google','openrouter','consensus'])
def test_unavailable_comparison_conditions_are_not_fabricated(setup,monkeypatch,condition):
    client,_,path,*_=prepare(setup,monkeypatch)
    assert start(client,path,condition)[0].status_code==409
    assert client.get(path,headers=OWNER).json()['items']==[]


def test_no_admin_bypass_strict_fields_and_fresh_approval(setup,monkeypatch):
    client,app,path,clock,*_=prepare(setup,monkeypatch)
    row=start(client,path)[0].json()
    for headers in (OTHER,ADMIN):
        assert client.get(path,headers=headers).status_code==404
        assert client.post(path,headers=headers,json={'request_id':str(uuid4()),'condition':'cloudflare'}).status_code==404
        assert client.post(path+'/'+row['id'],headers=headers,json={'request_id':str(uuid4()),'expected_revision':1,'action':'pause'}).status_code==404
    assert client.get(path).status_code==401
    assert command(client,path,row,'pause',expected_revision=True)[0].status_code==422
    assert command(client,path,row,'pause',elapsed_ms=100000)[0].status_code==422
    with app.state.repo.lock:
        data=app.state.repo.read();data['users']['local-researcher']['approved']=False;app.state.repo.write(data)
    assert client.get(path,headers=OWNER).status_code==403
    assert command(client,path,row,'heartbeat')[0].status_code==403


def test_parallel_start_and_lost_heartbeat_replay_do_not_double_count(setup,monkeypatch):
    client,_,path,clock,*_=prepare(setup,monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(lambda _:start(client,path)[0],range(2)))
    assert sorted(r.status_code for r in results)==[201,409]
    row=next(r.json() for r in results if r.status_code==201);clock[0]+=30
    beat,body=command(client,path,row,'heartbeat');assert beat.status_code==200
    clock[0]+=15
    assert client.post(path+'/'+row['id'],headers=OWNER,json=body).json()==beat.json()
    paused=command(client,path,beat.json(),'pause')[0].json();assert paused['active_ms']==45000
    assert client.post(path+'/'+row['id'],headers=OWNER,json=body).json()==paused


def test_backwards_clock_fails_without_mutation_and_raw_asr_is_not_required(setup,monkeypatch):
    client,app,path,clock,_,job,run=prepare(setup,monkeypatch)
    row=start(client,path)[0].json();before=deepcopy(app.state.repo.read());clock[0]-=1
    assert command(client,path,row,'heartbeat')[0].status_code==409 and app.state.repo.read()==before
    raw=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json';offline=raw.with_suffix('.offline');raw.rename(offline)
    try:
        clock[0]+=11
        assert command(client,path,row,'finish')[0].json()['active_ms']==10000
    finally:offline.rename(raw)


def test_repeated_heartbeats_keep_global_ownership_and_own_pause_does_not_return_source(setup,monkeypatch):
    client,app,path,clock,_,job,run=prepare(setup,monkeypatch)
    row=start(client,path)[0].json()
    for index in range(3):
        clock[0]+=30;row=command(client,path,row,'heartbeat')[0].json()
        assert row['active_ms']==(index+1)*30000
        assert client.get('/api/v1/study-active',headers=OWNER).json()['active']['id']==row['id']
        assert start(client,path)[0].status_code==409
    with app.state.repo.lock:
        data=app.state.repo.read();data['users']['local-researcher']['role']='collaborator';app.state.repo.write(data)
    pause={'request_id':str(uuid4()),'expected_revision':row['revision'],'project_id':job['project_id'],'job_id':job['id'],'run_id':run['id'],'session_id':row['id']}
    response=client.post('/api/v1/study-active/pause',headers=OWNER,json=pause)
    assert response.status_code==200 and response.json()['state']=='PAUSED'
    assert 'reference' not in response.json() and 'owner_name' not in response.json()
    assert client.post('/api/v1/study-active/pause',headers=OTHER,json=pause).status_code==404


def test_timing_is_counted_in_retention_and_running_measurement_blocks_approval(setup,monkeypatch):
    client,app,path,clock,_,job,_=prepare(setup,monkeypatch)
    base=path.split('/runs/')[0]+'/retention/preview';selection={'categories':['edit_history']}
    before=client.post(base,headers=OWNER,json=selection).json()
    row=start(client,path)[0].json();during=client.post(base,headers=OWNER,json=selection).json()
    assert during['complete'] and during['active_work']
    assert during['artifacts']['edit_history']['metadata_records']==before['artifacts']['edit_history']['metadata_records']+2
    clock[0]+=30;row=command(client,path,row,'finish')[0].json()
    after=client.post(base,headers=OWNER,json=selection).json()
    assert after['complete'] and not after['active_work']
    assert after['artifacts']['edit_history']['metadata_records']==before['artifacts']['edit_history']['metadata_records']+3
    assert after['fingerprint']!=during['fingerprint']


def test_archived_resume_and_changed_reference_are_blocked_but_pause_remains_available(setup,monkeypatch):
    client,app,path,clock,_,job,run=prepare(setup,monkeypatch)
    row=start(client,path)[0].json()
    with app.state.repo.lock:
        data=app.state.repo.read();next(p for p in data['projects'] if p['id']==job['project_id'])['archived']=True;app.state.repo.write(data)
    row=command(client,path,row,'pause')[0].json()
    assert row['state']=='PAUSED' and command(client,path,row,'resume')[0].status_code==409
    assert start(client,path)[0].status_code==409
    with app.state.repo.lock:
        data=app.state.repo.read();next(p for p in data['projects'] if p['id']==job['project_id'])['archived']=False
        data['transcription_runs'][job['project_id']][job['id']][run['id']]['providers']['cloudflare']['result_sha256']='f'*64;app.state.repo.write(data)
    assert command(client,path,row,'resume')[0].status_code==409


def test_measurement_and_history_pages_do_not_omit_or_duplicate_records(setup,monkeypatch):
    client,app,path,clock,_,job,run=prepare(setup,monkeypatch)
    row=start(client,path)[0].json();row=command(client,path,row,'pause')[0].json()
    prefix=path.removeprefix('/api/v1/').replace('/study-sessions','/study_sessions')
    with app.state.repo.lock:
        data=app.state.repo.read();docs=data['retention_documents']
        for _ in range(24):
            sid=str(uuid4());docs[prefix+'/'+sid]={**row,'id':sid}
        event_prefix=prefix+'/'+row['id']+'/events'
        for revision in range(3,64):
            eid=str(uuid4());docs[event_prefix+'/'+eid]={'id':eid,'action':'heartbeat','actor_uid':'local-researcher','created_at':row['updated_at'],
                'before_revision':revision-1,'after_revision':revision,'credited_ms':0,'excluded_gap_ms':0,'reason':''}
        app.state.repo.write(data)
    first=client.get(path,headers=OWNER).json();second=client.get(path,headers=OWNER,params={'cursor':first['next_cursor']}).json()
    assert len(first['items'])==20 and len(second['items'])==5 and second['next_cursor'] is None
    assert len({v['id'] for v in first['items']+second['items']})==25
    history_path=path+'/'+row['id']+'/history'
    h1=client.get(history_path,headers=OWNER).json();h2=client.get(history_path,headers=OWNER,params={'cursor':h1['next_cursor']}).json()
    assert [e['after_revision'] for e in h1['items']+h2['items']]==list(range(1,64))
    assert h2['next_cursor'] is None


@pytest.mark.parametrize('seconds,credited,state',[(0,0,'RUNNING'),(90,90000,'RUNNING'),(91,0,'PAUSED')])
def test_confirmation_gap_boundary_is_explicit(setup,monkeypatch,seconds,credited,state):
    client,_,path,clock,*_=prepare(setup,monkeypatch)
    row=start(client,path)[0].json();clock[0]+=seconds
    response=command(client,path,row,'heartbeat')[0]
    assert response.status_code==200,response.text
    assert response.json()['active_ms']==credited and response.json()['state']==state
    assert response.json()['excluded_gap_ms']==(seconds*1000 if seconds>90 else 0)
