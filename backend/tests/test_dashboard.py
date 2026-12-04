from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from test_uploads import OWNER, OTHER, ADMIN, setup
from test_transcription import ready, submit, run_all
from test_review import edit

URL = '/api/v1/dashboard/work'


def completed(setup):
    client, app, path, settings, job = ready(setup)
    run = submit(client,path)[0].json()
    run_all(app)
    run = app.state.transcription.repo.get(job['project_id'],job['id'],run['id'])
    return client, app, path, settings, job, run


def all_pages(client, headers=OWNER, **params):
    rows=[]; seen=set(); pages=[]
    while True:
        response=client.get(URL,headers=headers,params=params)
        assert response.status_code==200,response.text
        page=response.json();pages.append(page); rows.extend(page['items'])
        if not page['next_cursor']: break
        assert page['next_cursor'] not in seen
        seen.add(page['next_cursor']); params={**params,'cursor':page['next_cursor']}
        assert len(pages)<100
    assert len({row['id'] for row in rows})==len(rows)
    return rows,pages


def test_empty_pending_unauthenticated_and_admin_cannot_bypass_projects(setup):
    client,_,_,_=setup
    assert client.get(URL).status_code==401
    assert client.get(URL,headers={'Authorization':'Bearer mock-pending'}).status_code==403
    for headers in (OWNER,OTHER,ADMIN):
        response=client.get(URL,headers=headers)
        assert response.status_code==200,response.text
        assert response.json()['items']==[] and response.json()['next_cursor'] is None


def test_saved_review_states_are_separate_from_asr_success_and_reads_change_nothing(setup):
    client,app,path,_,job,run=completed(setup)
    transcript=path+f"/{run['id']}/transcript"
    before=deepcopy(app.state.repo.read())
    raw=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json'
    original=raw.read_bytes(); markers=list(app.state.jobs.storage.root.rglob('queue.json'))
    rows,_=all_pages(client,limit=1)
    assert len(rows)==2
    item=next(row for row in rows if row['kind']=='run')
    assert item['mode']=='mock' and item['status']=='SUCCEEDED' and item['can_open_review']
    assert item['review']=={'state':'NEEDS_REVIEW','total_segments':6,'reviewed_segments':0,'reason':None}
    assert app.state.repo.read()==before and raw.read_bytes()==original
    assert list(app.state.jobs.storage.root.rglob('queue.json'))==markers
    for segment in client.get(transcript,headers=OWNER).json()['segments']:
        assert edit(client,transcript,segment,text=segment['text'])[0].status_code==200
    item=next(row for row in all_pages(client)[0] if row['kind']=='run')
    assert item['review']['state']=='REVIEWED' and item['review']['reviewed_segments']==6
    segment=client.get(transcript,headers=OWNER).json()['segments'][0]
    assert edit(client,transcript,segment,status='UNRESOLVED')[0].status_code==200
    assert next(row for row in all_pages(client)[0] if row['kind']=='run')['review']['state']=='NEEDS_REVIEW'
    assert raw.read_bytes()==original
    assert app.state.transcription.repo.get(job['project_id'],job['id'],run['id'])['external_asr_calls']==0


def test_all_projects_shared_reading_archival_and_membership_bound_cursor(setup):
    client,app,path,_,job,run=completed(setup)
    other=client.post('/api/v1/projects',headers=OTHER,json={'title':'비공개 프로젝트'}).json()
    owner_extra=client.post('/api/v1/projects',headers=OWNER,json={'title':'빈 소유 프로젝트'}).json()
    assert client.get(URL,headers=OWNER).json()['scope']['project_count']==2
    client.get('/api/v1/me',headers=OTHER)
    pid=job['project_id']; project=f'/api/v1/projects/{pid}'
    share=client.post(project+'/collaborators',headers=OWNER,json={'revision':1,'email':'local-other@example.invalid'})
    assert share.status_code==200,share.text
    shared,pages=all_pages(client,OTHER,limit=1)
    assert len(shared)==2 and all(row['shared'] for row in shared)
    assert all(row['project_id']!=other['id'] for row in shared)
    assert client.get(URL,headers=ADMIN).json()['items']==[]
    first=client.get(URL,headers=OTHER,params={'limit':1}).json()
    assert first['next_cursor']
    assert client.get(URL,headers=OWNER,params={'cursor':first['next_cursor']}).status_code==409
    assert client.get(URL,headers=OTHER,params={'cursor':first['next_cursor'],'archived':True}).status_code==409
    assert client.request('DELETE',project+'/collaborators/local-other',headers=OWNER,json={'revision':share.json()['revision']}).status_code==200
    assert client.get(URL,headers=OTHER,params={'cursor':first['next_cursor']}).status_code==409
    assert all(row['project_id']!=pid for row in all_pages(client,OTHER)[0])
    current=client.get(project,headers=OWNER).json()
    assert client.request('DELETE',project,headers=OWNER,json={'revision':current['revision']}).status_code==200
    assert all(row['project_id']!=pid for row in all_pages(client)[0])
    archived=all_pages(client,archived=True)[0]
    assert len(archived)==2 and all(row['archived'] for row in archived)


def test_pages_do_not_silently_stop_at_50_jobs_or_20_runs_and_resume_after_restart(setup):
    client,app,path,settings,job,run=completed(setup)
    pid=job['project_id']
    with app.state.repo.lock:
        data=app.state.repo.read()
        for index in range(52):
            jid=str(uuid4());data['jobs'][pid][jid]={**job,'id':jid,'file_name':f'synthetic-{index}.wav'}
        for index in range(22):
            rid=str(uuid4());data['transcription_runs'][pid][job['id']][rid]={**run,'id':rid,'status':'FAILED',
                'providers':{provider:{**state,'status':'FAILED'} for provider,state in run['providers'].items()}}
        app.state.repo.write(data)
    rows,pages=all_pages(client,limit=7)
    assert len([row for row in rows if row['kind']=='upload'])==53
    assert len([row for row in rows if row['kind']=='run'])==23
    assert all(len(page['items'])<=7 for page in pages)
    assert pages[-1]['scope']['enumeration_complete']
    # Cursor keys deliberately expire when the server restarts.
    token=pages[0]['next_cursor'];assert token
    restarted=TestClient(create_app(settings))
    assert restarted.get(URL,headers=OWNER,params={'cursor':token}).status_code==409
    assert len(all_pages(restarted)[0])==len(rows)


@pytest.mark.parametrize('problem',['missing','tampered','limit','empty'])
def test_unavailable_reviews_are_explicit_not_reviewed_or_zero_counts(setup,monkeypatch,problem):
    client,app,_,_,job,run=completed(setup)
    path=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json'
    if problem=='missing': path.unlink()
    elif problem=='tampered': path.write_bytes(path.read_bytes()+b' ')
    elif problem=='limit':
        monkeypatch.setattr(app.state.dashboard.repo,'review_snapshot',lambda *args:({}, {str(i):{} for i in range(2001)}))
    else:
        monkeypatch.setattr(app.state.review.repo,'project',lambda *args:([],{},{}))
    item=next(row for row in all_pages(client)[0] if row['kind']=='run')
    assert item['review']['state']=='UNAVAILABLE' and not item['can_open_review']
    assert item['review']['reviewed_segments'] is None and item['review']['total_segments'] is None


def test_expired_invalid_cursor_and_query_bounds_fail_safely(setup):
    client,app,_,_,_,_=completed(setup)
    first=client.get(URL,headers=OWNER,params={'limit':1}).json()
    app.state.dashboard.clock=lambda:10**12
    assert client.get(URL,headers=OWNER,params={'cursor':first['next_cursor']}).status_code==409
    for token in ('invalid', first['next_cursor']+'x'):
        assert client.get(URL,headers=OWNER,params={'cursor':token}).status_code==409
    for params in ({'limit':0},{'limit':21},{'cursor':'a'*3001}):
        assert client.get(URL,headers=OWNER,params=params).status_code==422


def test_queued_runs_are_read_without_recovering_queue_or_expiring_upload(setup):
    client,app,path,_,job=ready(setup)
    run=submit(client,path)[0].json()
    marker=app.state.transcription.folder(job['id'],run['id'])/'queue.json';marker.unlink()
    before=deepcopy(app.state.repo.read())
    item=next(row for row in all_pages(client)[0] if row['kind']=='run')
    assert item['status']=='QUEUED' and item['review']['state']=='NOT_AVAILABLE'
    assert not marker.exists() and app.state.repo.read()==before


def test_access_change_during_listing_discards_entire_page(setup,monkeypatch):
    client,app,path,_,job,run=completed(setup)
    original=app.state.dashboard.row
    def changed(*args,**kwargs):
        row=original(*args,**kwargs)
        app.state.repo.mutate('local-researcher',job['project_id'],1,{'archived':True})
        return row
    monkeypatch.setattr(app.state.dashboard,'row',changed)
    response=client.get(URL,headers=OWNER,params={'limit':1})
    assert response.status_code==409 and 'items' not in response.json()


def test_empty_project_enumeration_is_bounded_and_can_continue(setup,monkeypatch):
    client,app,_,_=setup
    from app.schemas.models import ProjectInput
    for index in range(63):
        app.state.repo.create_project('local-researcher',ProjectInput(title=f'빈 연구 {index}'))
    calls=[];original=app.state.dashboard.repo.next_record
    def observed(*args,**kwargs):
        calls.append(1)
        return original(*args,**kwargs)
    monkeypatch.setattr(app.state.dashboard.repo,'next_record',observed)
    first=client.get(URL,headers=OWNER).json()
    assert len(calls)==60 and not first['scope']['enumeration_complete']
    assert first['items']==[] and first['next_cursor']
    after=client.get(URL,headers=OWNER,params={'cursor':first['next_cursor']}).json()
    assert after['scope']['enumeration_complete'] and after['items']==[]


def test_expensive_work_pages_share_existing_analysis_throttle(setup,monkeypatch):
    client,app,_,_=setup
    policy=app.state.operations.cached_limits()
    monkeypatch.setattr(app.state.operations,'cached_limits',lambda:{**policy,'analysis_per_minute':1})
    assert client.get(URL,headers=OWNER).status_code==200
    denied=client.get(URL,headers=OWNER)
    assert denied.status_code==429 and denied.headers['retry-after']


def test_overview_tracks_active_manual_delete_undo_and_split_without_counting_replaced_rows(setup,monkeypatch):
    from test_review import completed as live_completed
    from test_review_insert import add
    from test_review_delete import remove
    from test_review_structure import split, split_payload
    client,app,path,_,job,run=live_completed(setup,monkeypatch)
    source=client.get(path,headers=OWNER).json()
    assert edit(client,path,source['segments'][0])[0].status_code==200
    def summary():
        return next(row for row in all_pages(client)[0] if row['kind']=='run')['review']
    assert summary()['state']=='REVIEWED'
    source=client.get(path,headers=OWNER).json()
    added,_=add(client,path,source)
    assert summary()=={'state':'NEEDS_REVIEW','total_segments':2,'reviewed_segments':1,'reason':None}
    removed,_=remove(client,path,added)
    assert summary()=={'state':'REVIEWED','total_segments':1,'reviewed_segments':1,'reason':None}
    undo=client.post(path+'/undo',headers=OWNER,json={'request_id':str(uuid4()),
        'structure_revision':removed['structure_revision'],'target_event_id':removed['structure_undo']['event_id']})
    assert undo.status_code==200,undo.text
    assert summary()['total_segments']==2 and summary()['state']=='NEEDS_REVIEW'
    divided=split(client,path,split_payload(undo.json()['transcript']))
    assert len(divided['segments'])==3 and summary()['total_segments']==3


def test_no_transcript_names_text_hashes_or_consents_in_metadata_payload(setup):
    client,app,_,_,job,run=completed(setup)
    rows,_=all_pages(client)
    payload=str(rows)
    source=app.state.transcription.read_result(run,'cloudflare')
    assert source['transcript']['segments'][0]['text'] not in payload
    assert job['sha256'] not in payload and 'consent' not in payload and 'result_sha256' not in payload
    assert 'owner_uid' not in payload and 'reviewed_by' not in payload
