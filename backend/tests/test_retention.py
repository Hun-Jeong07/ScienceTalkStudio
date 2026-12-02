from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import hashlib
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_uploads import OWNER,OTHER,ADMIN,setup
from test_review import completed,edit

POLICY='/api/v1/retention-policy'
ADMIN_POLICY='/api/v1/admin/retention-policy'


def prepare(setup,monkeypatch):
    client,app,review,settings,job,run=completed(setup,monkeypatch)
    path=f"/api/v1/projects/{job['project_id']}/jobs/{job['id']}"
    return client,app,path,review,settings,job,run


def preview(client,path,categories=None):
    response=client.post(path+'/retention/preview',headers=OWNER,json={'categories':categories or ['original_audio','asr_original']})
    assert response.status_code==200,response.text
    return response.json()


def request(client,path,selection=None,**changes):
    selection=selection or preview(client,path)
    body={'request_id':str(uuid4()),'preview_token':selection['preview_token'],'categories':selection['categories'],'reason':'research_complete',**changes}
    response=client.post(path+'/deletion-requests',headers=OWNER,json=body)
    return response,body


def admin_path(path,rid):return path.replace('/api/v1/','/api/v1/admin/')+'/deletion-requests/'+rid


def decide(client,path,row,action='approve',**changes):
    base=admin_path(path,row['id'])
    token=client.post(base+'/preview',headers=ADMIN).json()['preview_token'] if action=='approve' else None
    body={'request_id':str(uuid4()),'expected_revision':row['revision'],'action':action,'reason':'합성 요청 검토','preview_token':token,**changes}
    return client.post(base+'/decision',headers=ADMIN,json=body),body


def test_default_policy_preview_is_bounded_read_only_and_no_execution_endpoint(setup,monkeypatch):
    client,app,path,review,_,job,run=prepare(setup,monkeypatch)
    before=deepcopy(app.state.repo.read()); files=[app.state.jobs.storage.folder(job['id'])/'original.audio',app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json']
    hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in files]
    policy=client.get(POLICY,headers=OWNER).json()
    assert policy['revision']==0 and all(v is None for v in policy['policy']['days'].values()) and not policy['execution_available']
    report=preview(client,path)
    assert report['complete'] and not report['active_work'] and not report['execution_available']
    assert report['artifacts']['original_audio']['local_files']==1 and report['artifacts']['asr_original']['local_files']==2
    assert all(v['due'] is None for v in report['artifacts'].values())
    assert job['file_name'] not in str(report) and job['sha256'] not in str(report)
    assert report['external_provider_copies']=='unknown' and report['editor_depends_on_asr_original']
    assert client.get(path+'/retention',headers=OWNER).json()['items']==[]
    assert app.state.repo.read()==before and [hashlib.sha256(p.read_bytes()).hexdigest() for p in files]==hashes
    assert client.delete(path+'/retention',headers=OWNER).status_code==405
    assert client.post(path+'/retention/execute',headers=OWNER,json={}).status_code==404


def test_policy_authority_revision_idempotency_history_restart_and_due_dates(setup,monkeypatch):
    client,app,path,_,settings,_,_=prepare(setup,monkeypatch)
    body={'request_id':str(uuid4()),'expected_revision':0,'reason':'합성 정책','policy':{'days':{'original_audio':0,'asr_original':30},'authority':'TEST-IRB, 실제 정책 아님'}}
    assert client.put(ADMIN_POLICY,headers=OWNER,json=body).status_code==403
    saved=client.put(ADMIN_POLICY,headers=ADMIN,json=body);assert saved.status_code==200,saved.text
    assert saved.json()['revision']==1
    assert client.put(ADMIN_POLICY,headers=ADMIN,json=body).json()==saved.json()
    assert client.put(ADMIN_POLICY,headers=ADMIN,json={**body,'reason':'다른 내용'}).status_code==409
    assert client.put(ADMIN_POLICY,headers=ADMIN,json={**body,'request_id':str(uuid4())}).status_code==409
    assert TestClient(create_app(settings)).get(POLICY,headers=OWNER).json()==saved.json()
    report=preview(client,path)
    assert report['artifacts']['original_audio']['due'] is True and report['artifacts']['asr_original']['due'] is False
    assert report['artifacts']['edit_history']['due'] is None
    history=client.get(ADMIN_POLICY+'/history',headers=ADMIN).json()
    assert history['items'][0]['reason']=='합성 정책' and 'fingerprint' not in str(history)
    assert client.get(ADMIN_POLICY+'/history',headers=OWNER).status_code==403


@pytest.mark.parametrize('policy',[{'days':{'original_audio':True}},{'days':{'original_audio':'3'}},{'days':{'original_audio':-1}},
    {'days':{'original_audio':3.1}},{'days':{'original_audio':36501}},{'days':{'original_audio':30}},
    {'automatic_execution':True},{'automatic_execution':0},{'days':{'unknown':1}}])
def test_policy_strict_validation_never_schedules_deletion(setup,monkeypatch,policy):
    client,_,_,_,_,_,_=prepare(setup,monkeypatch)
    response=client.put(ADMIN_POLICY,headers=ADMIN,json={'request_id':str(uuid4()),'expected_revision':0,'reason':'검증','policy':policy})
    assert response.status_code==422
    assert client.get(POLICY,headers=OWNER).json()['revision']==0


def test_request_approval_withdrawal_is_audited_and_never_changes_research_data(setup,monkeypatch):
    client,app,path,review,settings,job,run=prepare(setup,monkeypatch)
    original=client.get(review,headers=OWNER).json();records=app.state.review.repo.snapshot(run)
    raw=(app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json').read_bytes()
    response,body=request(client,path);assert response.status_code==201,response.text
    row=response.json();assert row['status']=='REQUESTED' and row['revision']==1
    assert TestClient(create_app(settings)).post(path+'/deletion-requests',headers=OWNER,json=body).json()==row
    assert client.post(path+'/deletion-requests',headers=OWNER,json={**body,'reason':'other'}).status_code==409
    assert client.get('/api/v1/admin/deletion-requests',headers=OWNER).status_code==403
    assert client.get('/api/v1/admin/deletion-requests',headers=ADMIN).json()['items'][0]['id']==row['id']
    approved,decision=decide(client,path,row);assert approved.status_code==200,approved.text
    row=approved.json();assert row['status']=='APPROVED' and not row['execution_available'] and row['approval_scope']=='metadata_review_only'
    assert TestClient(create_app(settings)).post(admin_path(path,row['id'])+'/decision',headers=ADMIN,json=decision).json()==row
    withdrawn=client.post(path+'/deletion-requests/'+row['id']+'/withdraw',headers=OWNER,json={'request_id':str(uuid4()),'expected_revision':2,'action':'withdraw','reason':'요청 철회'})
    assert withdrawn.status_code==200 and withdrawn.json()['status']=='WITHDRAWN'
    assert decide(client,path,withdrawn.json())[0].status_code==409
    events=client.get(path+'/deletion-requests/'+row['id']+'/history',headers=OWNER).json()['items']
    assert {e['action'] for e in events}=={'request','approve','withdraw'}
    assert 'creation_fingerprint' not in str(events)
    assert client.get(review,headers=OWNER).json()==original and app.state.review.repo.snapshot(run)==records
    assert (app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json').read_bytes()==raw
    assert app.state.jobs.repo.get(job['project_id'],job['id'])['status']=='READY'


def test_hold_changes_and_review_edit_make_previews_stale(setup,monkeypatch):
    client,app,path,review,_,_,_=prepare(setup,monkeypatch)
    stale=preview(client,path)
    segment=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,segment,text='합성 수정')[0].status_code==200
    assert request(client,path,stale)[0].status_code==409
    response,_=request(client,path);row=response.json()
    hold={'request_id':str(uuid4()),'expected_revision':0,'active':True,'reason':'자료 보호'}
    assert client.put(path+'/retention/hold',headers=OWNER,json=hold).status_code==200
    assert client.put(path+'/retention/hold',headers=OWNER,json=hold).status_code==200
    assert decide(client,path,row)[0].status_code==409
    assert client.put(path+'/retention/hold',headers=OWNER,json={**hold,'request_id':str(uuid4()),'expected_revision':1,'active':False}).status_code==200
    assert decide(client,path,row)[0].status_code==200
    assert len(client.get(path+'/retention/hold/history',headers=OWNER).json()['items'])==2


def test_tokens_are_bound_to_selection_user_purpose_and_expiry(setup,monkeypatch):
    client,app,path,_,_,_,_=prepare(setup,monkeypatch)
    report=preview(client,path,['original_audio'])
    assert request(client,path,report,categories=['asr_original'])[0].status_code==409
    original_clock=app.state.retention.clock;stamp=original_clock();app.state.retention.clock=lambda:stamp+601
    assert request(client,path,report)[0].status_code==409
    app.state.retention.clock=original_clock
    row=request(client,path)[0].json()
    token=client.post(admin_path(path,row['id'])+'/preview',headers=ADMIN).json()['preview_token']
    assert request(client,path,preview_token=token)[0].status_code==409
    for headers in (OTHER,ADMIN):
        assert client.get(path+'/retention',headers=headers).status_code==404
        assert client.post(path+'/retention/preview',headers=headers,json={'categories':['original_audio']}).status_code==404
    assert client.post(path+'/retention/preview',json={'categories':['original_audio']}).status_code==401


def test_active_work_incomplete_inventory_and_corrupt_policy_fail_closed(setup,monkeypatch):
    client,app,path,_,_,job,_=prepare(setup,monkeypatch)
    row=request(client,path)[0].json()
    original=app.state.retention.repo.material
    monkeypatch.setattr(app.state.retention.repo,'material',lambda *args:(original(*args)[0],False))
    assert decide(client,path,row)[0].status_code==409
    monkeypatch.setattr(app.state.retention.repo,'material',original)
    with app.state.repo.lock:
        data=app.state.repo.read();data['jobs'][job['project_id']][job['id']]['status']='VALIDATING';app.state.repo.write(data)
    assert decide(client,path,row)[0].status_code==409
    with app.state.repo.lock:
        data=app.state.repo.read();data.setdefault('retention_documents',{})['operational_settings/retention']={'revision':1,'policy':{'automatic_execution':True}};app.state.repo.write(data)
    assert client.get(POLICY,headers=OWNER).status_code==503


def test_two_policy_updates_commit_once_and_admin_revocation_is_checked_in_transaction(setup,monkeypatch):
    client,app,path,_,_,_,_=prepare(setup,monkeypatch)
    body={'expected_revision':0,'reason':'합성 정책','policy':{}}
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:client.put(ADMIN_POLICY,headers=ADMIN,json={**body,'request_id':str(uuid4())}).status_code,range(2)))
    assert sorted(results)==[200,409]
    row=request(client,path)[0].json();base=admin_path(path,row['id'])
    token=client.post(base+'/preview',headers=ADMIN).json()['preview_token']
    original=app.state.retention.repo.atomic
    def revoke(paths,change):
        with app.state.repo.lock:
            data=app.state.repo.read();data['users']['local-admin'].update(role='pending',approved=False);app.state.repo.write(data)
        return original(paths,change)
    monkeypatch.setattr(app.state.retention.repo,'atomic',revoke)
    response=client.post(base+'/decision',headers=ADMIN,json={'request_id':str(uuid4()),'expected_revision':1,'action':'approve','reason':'검토','preview_token':token})
    assert response.status_code==403
    assert client.get(path+'/deletion-requests',headers=OWNER).json()['items'][0]['status']=='REQUESTED'


def test_pagination_scope_and_audit_request_id_collision_are_rejected(setup,monkeypatch):
    client,_,path,_,_,_,_=prepare(setup,monkeypatch)
    report=preview(client,path)
    for _ in range(21):assert request(client,path,report)[0].status_code==201
    page=client.get(path+'/deletion-requests',headers=OWNER).json()
    assert len(page['items'])==20 and page['next_cursor']
    second=client.get(path+'/deletion-requests',headers=OWNER,params={'cursor':page['next_cursor']}).json()
    assert len(second['items'])==1 and not second['next_cursor']
    assert len({row['id'] for row in page['items']+second['items']})==21
    assert client.get('/api/v1/admin/deletion-requests',headers=ADMIN,params={'cursor':page['next_cursor']}).status_code==409
    row=page['items'][0]
    response,_=decide(client,path,row,request_id=row['id'])
    assert response.status_code==409
    assert len(client.get(admin_path(path,row['id'])+'/history',headers=ADMIN).json()['items'])==1


def test_real_metadata_scan_budget_is_explicit_and_blocks_approval(setup,monkeypatch):
    client,app,path,_,_,job,run=prepare(setup,monkeypatch)
    with app.state.repo.lock:
        data=app.state.repo.read()
        data.setdefault('reviews',{})[f"{job['project_id']}:{job['id']}:{run['id']}"]={'segments':{},'edits':{f'test-{i}':{'created_at':job['created_at']} for i in range(2001)}}
        app.state.repo.write(data)
    report=preview(client,path,['edit_history'])
    assert not report['complete'] and report['artifacts']['edit_history']['metadata_records']==2000
    row=request(client,path,report)[0].json()
    assert decide(client,path,row)[0].status_code==409


def test_archived_project_owner_can_request_and_forged_execution_fields_fail(setup,monkeypatch):
    client,app,path,_,_,job,_=prepare(setup,monkeypatch)
    project_path='/api/v1/projects/'+job['project_id']
    project=client.get(project_path,headers=OWNER).json()
    assert client.request('DELETE',project_path,headers=OWNER,json={'revision':project['revision']}).status_code==200
    report=preview(client,path)
    assert request(client,path,report,status='EXECUTED')[0].status_code==422
    row=request(client,path,report)[0].json()
    rejected,_=decide(client,path,row,action='reject')
    assert rejected.status_code==200 and rejected.json()['status']=='REJECTED'
    assert decide(client,path,rejected.json())[0].status_code==409
