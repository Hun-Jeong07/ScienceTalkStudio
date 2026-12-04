import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.main import create_app
from app.config import Settings
from test_uploads import OWNER, OTHER, ADMIN

MINE='/api/v1/access-audit/mine'
GLOBAL='/api/v1/admin/access-audit'
KEY='ab'*32


def prepared(tmp_path, **changes):
    settings=Settings(_env_file=None,app_env='test',local_data_dir=tmp_path,access_audit_enabled=True,
        access_audit_key=KEY,access_audit_retention_days=7,access_audit_authority='합성 테스트 전용 보존 근거',**changes)
    app=create_app(settings);client=TestClient(app)
    project=client.post('/api/v1/projects',headers=OWNER,json={'title':'private-synthetic-name'}).json()
    return client,app,settings,project


def rows(client, headers=OWNER, path=MINE, **params):
    result=[]
    for _ in range(30):
        response=client.get(path,headers=headers,params=params)
        assert response.status_code==200,response.text
        data=response.json();result.extend(data['items'])
        if not data['next_cursor']: return result
        params={**params,'cursor':data['next_cursor']}
    pytest.fail('Audit pagination did not terminate')


def test_disabled_default_does_not_create_files_or_change_sources(tmp_path):
    settings=Settings(_env_file=None,app_env='test',local_data_dir=tmp_path)
    app=create_app(settings);client=TestClient(app)
    client.post('/api/v1/projects',headers=OWNER,json={'title':'합성'})
    before=deepcopy(app.state.repo.read())
    response=client.get(MINE,headers=OWNER)
    assert response.status_code==200 and response.json()['items']==[]
    assert response.json()['policy']['enabled'] is False
    assert not app.state.access_audit.repo.path.exists() and not (tmp_path/'access-audit').exists()
    assert app.state.repo.read()==before


@pytest.mark.parametrize('key,days,authority',[('',7,'근거'),('not-a-key',7,'근거'),(KEY,None,'근거'),(KEY,7,' '),(KEY,0,'근거')])
def test_activation_requires_explicit_secret_retention_and_basis(tmp_path,key,days,authority):
    with pytest.raises(ValidationError) as failure:
        Settings(_env_file=None,app_env='test',local_data_dir=tmp_path,access_audit_enabled=True,
            access_audit_key=key,access_audit_retention_days=days,access_audit_authority=authority)
    assert KEY not in str(failure.value)


def test_verified_actor_target_and_headers_only_without_sensitive_content(tmp_path):
    client,app,_,project=prepared(tmp_path)
    path='/api/v1/projects/'+project['id']
    before=deepcopy(app.state.repo.read())
    response=client.get(path+'?secret=do-not-record-query',headers={**OWNER,'User-Agent':'do-not-record-agent','X-Forwarded-For':'192.0.2.123'})
    assert response.status_code==200 and response.headers['cache-control']=='no-store'
    current=rows(client)[0]
    assert current['stage']=='HEADERS' and current['status']==200 and current['action']=='PROJECT'
    assert current['actor_ref']==app.state.access_audit.reference('actor','local-researcher')
    assert current['project_ref']==app.state.access_audit.reference('project',project['id'])
    assert current['role']=='researcher' and current['approved']==1 and current['finished']>=current['started']
    assert 'mac' not in current and 'policy_ref' not in current
    data=app.state.access_audit.repo.path.read_bytes()
    for secret in ('private-synthetic-name','do-not-record-query','do-not-record-agent','192.0.2.123',
                   'local-researcher','mock-researcher',project['id'],KEY,'@example.invalid','합성 테스트 전용 보존 근거'):
        assert secret.encode() not in data
    assert app.state.repo.read()==before


def test_mine_global_permissions_and_inspection_does_not_collect_itself(tmp_path):
    client,app,_,project=prepared(tmp_path)
    path='/api/v1/projects/'+project['id']
    assert client.get(path,headers=OTHER).status_code==404
    mine=rows(client); other=rows(client,OTHER)
    assert mine and len(other)==1 and other[0]['status']==404
    assert all(row['actor_ref']!=other[0]['actor_ref'] for row in mine)
    assert client.get(GLOBAL,headers=OWNER).status_code==403
    assert client.get(GLOBAL).status_code==401
    global_rows=rows(client,ADMIN,GLOBAL)
    assert len(global_rows)==len(mine)+len(other)
    before=app.state.access_audit.repo.path.read_bytes()
    for _ in range(3): rows(client,ADMIN,GLOBAL)
    assert app.state.access_audit.repo.path.read_bytes()==before
    client.get('/api/v1/me',headers=ADMIN)
    assert client.patch('/api/v1/admin/users/local-researcher',headers=ADMIN,json={'role':'pending'}).status_code==200
    assert client.get(MINE,headers=OWNER).status_code==403
    assert client.get(GLOBAL,headers=OWNER).status_code==403


def test_denied_anonymous_invalid_body_and_unmatched_paths_are_sanitized(tmp_path):
    client,app,_,project=prepared(tmp_path)
    assert client.get('/api/v1/projects/'+project['id']).status_code==401
    assert client.post('/api/v1/projects',headers=OWNER,json={'title':'','description':'private-body-fragment'}).status_code==422
    assert client.get('/api/v1/private-path-fragment?token=private-query-fragment').status_code==404
    global_rows=rows(client,ADMIN,GLOBAL)
    assert any(row['actor_ref'] is None and row['status']==401 for row in global_rows)
    assert any(row['action']=='UNMATCHED' and row['status']==404 for row in global_rows)
    data=app.state.access_audit.repo.path.read_bytes()
    assert all(value not in data for value in (b'private-body-fragment',b'private-path-fragment',b'private-query-fragment'))


def test_cursor_scope_filters_restart_retention_and_frozen_anchor(tmp_path):
    client,app,settings,project=prepared(tmp_path)
    path='/api/v1/projects/'+project['id']
    for _ in range(4):client.get(path,headers=OWNER)
    first=client.get(MINE,headers=OWNER,params={'limit':2}).json()
    token=first['next_cursor'];assert token
    client.get(path,headers=OWNER)
    next_page=client.get(MINE,headers=OWNER,params={'limit':50,'cursor':token}).json()
    assert all(row['seq']<first['items'][-1]['seq'] for row in next_page['items'])
    assert client.get(MINE,headers=OTHER,params={'cursor':token}).status_code==409
    assert client.get(GLOBAL,headers=ADMIN,params={'cursor':token}).status_code==409
    assert client.get(MINE,headers=OWNER,params={'cursor':token,'view':'denied'}).status_code==409
    restarted=TestClient(create_app(settings))
    assert len(rows(restarted))==6
    assert restarted.get(MINE,headers=OWNER,params={'cursor':token}).status_code==409
    stamp=app.state.access_audit.clock()
    app.state.access_audit.clock=lambda:stamp+901
    assert client.get(MINE,headers=OWNER,params={'cursor':token}).status_code==409
    app.state.access_audit.clock=lambda:stamp+8*86400
    assert rows(client)==[]
    assert app.state.access_audit.prune()==6
    assert rows(client)==[]


def test_write_reservation_and_actor_binding_fail_before_project_mutation(tmp_path,monkeypatch):
    client,app,_,_=prepared(tmp_path)
    before=deepcopy(app.state.repo.read())
    def broken(*args,**kwargs): raise sqlite3.OperationalError('private failure text')
    with monkeypatch.context() as patch:
        patch.setattr(app.state.access_audit.repo,'reserve',broken)
        result=client.post('/api/v1/projects',headers=OWNER,json={'title':'must-not-exist'})
        assert result.status_code==503 and 'private failure text' not in result.text
    with monkeypatch.context() as patch:
        patch.setattr(app.state.access_audit.repo,'bind',broken)
        assert client.post('/api/v1/projects',headers=OWNER,json={'title':'must-not-exist'}).status_code==503
    assert app.state.repo.read()==before


@pytest.mark.parametrize('failure',[sqlite3.OperationalError,RuntimeError])
def test_final_record_failure_retains_started_and_original_success_not_duplicate_retry(tmp_path,monkeypatch,failure):
    client,app,_,_=prepared(tmp_path)
    def broken(*args,**kwargs): raise failure('private finalize text')
    with monkeypatch.context() as patch:
        patch.setattr(app.state.access_audit.repo,'finish',broken)
        response=client.post('/api/v1/projects',headers=OWNER,json={'title':'committed-once'})
        assert response.status_code==201,response.text
    pending=rows(client,view='pending')
    assert len(pending)==1 and pending[0]['stage']=='STARTED' and pending[0]['status'] is None
    assert pending[0]['actor_ref']==app.state.access_audit.reference('actor','local-researcher')
    assert app.state.access_audit.last_error=='STORAGE'
    assert len([p for p in app.state.repo.read()['projects'] if p['title']=='committed-once'])==1


def test_server_failure_and_stream_headers_do_not_store_exception_or_claim_download_completion(tmp_path):
    from fastapi.responses import StreamingResponse
    client,app,_,_=prepared(tmp_path)
    @app.get('/api/v1/test-failure')
    def fail(): raise RuntimeError('private exception fragment')
    @app.get('/api/v1/test-stream')
    def stream():
        async def body():
            yield b'chunk'
            raise RuntimeError('private stream fragment')
        return StreamingResponse(body())
    safe=TestClient(app,raise_server_exceptions=False)
    assert safe.get('/api/v1/test-failure').status_code==500
    assert safe.get('/api/v1/test-stream').status_code==200
    recorded=rows(client,ADMIN,GLOBAL)
    assert any(row['status']==500 for row in recorded)
    assert any(row['status']==200 and row['stage']=='HEADERS' for row in recorded)
    assert b'private exception fragment' not in app.state.access_audit.repo.path.read_bytes()
    assert b'private stream fragment' not in app.state.access_audit.repo.path.read_bytes()


def test_capacity_does_not_overwrite_old_records_or_run_handler(tmp_path):
    client,app,_,project=prepared(tmp_path,access_audit_max_records=100)
    path='/api/v1/projects/'+project['id']
    for _ in range(99): assert client.get(path,headers=OWNER).status_code==200
    before=deepcopy(app.state.repo.read())
    assert client.post('/api/v1/projects',headers=OWNER,json={'title':'blocked'}).status_code==503
    assert app.state.repo.read()==before and len(rows(client))==100
    assert rows(client,ADMIN,GLOBAL)


def test_tampering_wrong_key_and_disabled_restart_do_not_overwrite_audit(tmp_path):
    client,app,settings,_=prepared(tmp_path)
    file=app.state.access_audit.repo.path
    before=file.read_bytes()
    settings.access_audit_key=SecretStr('cd'*32)
    wrong=TestClient(create_app(settings))
    assert wrong.get('/api/v1/projects',headers=OWNER).status_code==503
    assert wrong.get(MINE,headers=OWNER).status_code==503
    assert file.read_bytes()==before
    settings.access_audit_key=SecretStr(KEY)
    with sqlite3.connect(file) as db: db.execute("UPDATE events SET status=403 WHERE seq=1")
    assert client.get(MINE,headers=OWNER).status_code==503
    settings.access_audit_enabled=False
    disabled=TestClient(create_app(settings))
    before=file.read_bytes()
    assert disabled.get(MINE,headers=OWNER).json()['items']==[]
    assert file.read_bytes()==before


def test_concurrent_requests_remain_unique_and_reject_invalid_query_values(tmp_path):
    client,app,_,project=prepared(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses=list(pool.map(lambda _:client.get('/api/v1/projects/'+project['id'],headers=OWNER).status_code,range(12)))
    assert statuses==[200]*12
    events=rows(client)
    assert len(events)==13 and len({event['event_id'] for event in events})==13
    assert all(event['stage']=='HEADERS' for event in events)
    for params in ({'limit':0},{'limit':51},{'view':'unsafe'},{'cursor':'broken'}):
        assert client.get(MINE,headers=OWNER,params=params).status_code in {409,422}


def test_tampered_expiry_is_not_silently_deleted_by_retention(tmp_path):
    client,app,_,_=prepared(tmp_path)
    with sqlite3.connect(app.state.access_audit.repo.path) as db:
        db.execute('UPDATE events SET expires=1 WHERE seq=1')
    assert app.state.access_audit.prune()==0 and app.state.access_audit.last_error=='CLEANUP'
    with sqlite3.connect(app.state.access_audit.repo.path) as db:
        assert db.execute('SELECT count(*) FROM events').fetchone()[0]==1
    assert client.get('/api/v1/projects',headers=OWNER).status_code==503


def test_retention_worker_and_health_preflight_inspection_scope(tmp_path,monkeypatch):
    import threading
    client,app,_,_=prepared(tmp_path)
    before=app.state.access_audit.repo.path.read_bytes()
    assert client.get('/health').status_code==200
    assert client.options('/api/v1/projects',headers={'Origin':'http://localhost:5173','Access-Control-Request-Method':'GET'}).status_code==200
    assert app.state.access_audit.repo.path.read_bytes()==before
    called=threading.Event()
    monkeypatch.setattr(app.state.access_audit,'prune',lambda:called.set())
    app.state.access_audit.start()
    assert called.wait(2)
    worker=app.state.access_audit.worker;app.state.access_audit.start()
    assert app.state.access_audit.worker is worker
    app.state.access_audit.stop();assert not worker.is_alive()


def test_new_retention_policy_does_not_retroactively_shorten_older_entries(tmp_path):
    client,app,settings,_=prepared(tmp_path)
    stamp=app.state.access_audit.clock()
    old=rows(client)[0]
    settings.access_audit_retention_days=1;settings.access_audit_authority='새 합성 보존 근거'
    changed_app=create_app(settings);changed_app.state.access_audit.clock=lambda:stamp
    changed=TestClient(changed_app)
    assert changed.get('/api/v1/projects',headers=OWNER).status_code==200
    changed_app.state.access_audit.clock=lambda:stamp+2*86400
    remaining=rows(changed)
    assert len(remaining)==1 and remaining[0]['event_id']==old['event_id'] and remaining[0]['expires']==old['expires']
    assert changed_app.state.access_audit.prune()==1
