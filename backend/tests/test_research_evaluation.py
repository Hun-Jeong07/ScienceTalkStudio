from copy import deepcopy
from datetime import datetime,timezone
import csv,hashlib,io,json,random
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.research_evaluation import automatic,sha
from app.services.validation import evaluate
from test_uploads import OWNER,OTHER,ADMIN,setup
from test_demo_experience import demo
from test_review import edit


def prepared(setup,monkeypatch,reviewed=True):
    client,app,runs,settings,job,run,*_=demo(setup,monkeypatch)
    review=f"{runs}/{run['id']}/transcript"
    if reviewed:
        for segment in client.get(review,headers=OWNER).json()['segments']:
            assert edit(client,review,segment,text=segment['text'])[0].status_code==200
    base=f"{runs}/{run['id']}/evaluation"
    source=client.get(base+'/sources',headers=OWNER)
    assert source.status_code==200,source.text
    sources=source.json()
    units=[{'id':f'u{index+1}','text':text,'speaker':'화자 A','negation_check':index==1,
            'terms':['높이'] if index==0 else [],'overlap':index==2}
           for index,text in enumerate(sources['conditions']['cloudflare']['text'].splitlines())]
    body={'request_id':str(uuid4()),'source_fingerprint':sources['source_fingerprint'],'label':'합성 연구 평가',
          'reference_basis':'내장 합성 평가 기준','reference_kind':'synthetic_example','reference_checked':True,
          'reference_independent':False,'consent':'authorized_non_student_reference','units':units,'assessments':{}}
    return client,app,base,review,settings,job,run,sources,body


def report(client,base,body,headers=OWNER):
    response=client.post(base+'/reports',headers=headers,json=body)
    assert response.status_code==201,response.text
    return response.json()


def test_exact_unicode_word_counts_and_long_inputs_keep_normalization_explicit():
    assert automatic('가 나','가나')['cer']['errors']==0
    assert automatic('가 나','가나')['wer']['errors']==2
    assert automatic('A 3 kg.','a 3 kg')['cer']['errors']==2
    assert automatic('가'*10000,'가'*9999+'나')['cer']['errors']==1
    rng=random.Random(21)
    for _ in range(30):
        ref=''.join(rng.choices('가나다 ab',k=20));hyp=''.join(rng.choices('가나다 ab',k=18))
        old=evaluate(ref,hyp);new=automatic(ref,hyp)
        assert all(old[metric]['errors']==new[metric]['errors'] and old[metric]['rate']==new[metric]['rate'] for metric in ('cer','wer'))


def test_preview_binds_all_five_sources_but_does_not_claim_multistage_or_truth(setup,monkeypatch):
    client,app,base,_,_,job,run,sources,body=prepared(setup,monkeypatch)
    before=deepcopy(app.state.repo.read())
    folder=app.state.transcription.folder(job['id'],run['id'])
    files={p.name:p.read_bytes() for p in folder.glob('*.json')}
    response=client.post(base+'/preview',headers=OWNER,json=body)
    assert response.status_code==200,response.text
    result=response.json()
    assert len(result['conditions'])==5 and all(row['available'] for row in result['conditions'].values())
    assert result['conditions']['cloudflare']['metrics']['cer']['rate']==0
    assert result['conditions']['openrouter']['metrics']['cer']['rate']>0
    assert result['reference_kind']=='synthetic_example' and result['mode']=='mock'
    assert result['five_condition_design_complete'] is False and result['improvement_claim_allowed'] is False
    assert result['capture']['conditions']['assisted_review']['multistage_verified'] is False
    assert all(row['human']['omission']['rate'] is None for row in result['conditions'].values())
    assert result['conditions']['cloudflare']['timing']['review_active_ms'] is None
    assert result['conditions']['cloudflare']['human']['omission']['unscored']==6
    assert app.state.repo.read()==before
    assert {p.name:p.read_bytes() for p in folder.glob('*.json')}==files
    assert app.state.transcription.repo.get(job['project_id'],job['id'],run['id'])['external_asr_calls']==0


def test_human_metric_numerators_denominators_and_unscored_are_independent(setup,monkeypatch):
    client,_,base,_,_,_,_,_,body=prepared(setup,monkeypatch)
    body['assessments']={'cloudflare':{'scores':{
        'u1':{'presence':'present','reviewed':'yes','terms':['error'],'speaker':'correct'},
        'u2':{'presence':'missing','negation':'error','speaker':'error','reviewed':'no'},
        'u3':{'overlap':'correct'},
    }}}
    response=client.post(base+'/preview',headers=OWNER,json=body);assert response.status_code==200,response.text
    metrics=response.json()['conditions']['cloudflare']['human']
    assert metrics['omission']=={'numerator':1,'denominator':2,'eligible':6,'unscored':4,'rate':0.5,'complete':False}
    assert metrics['negation']['rate']==1 and metrics['negation']['complete']
    assert metrics['term']['numerator']==1 and metrics['term']['denominator']==1
    assert metrics['speaker']['rate']==0.5 and metrics['speaker']['unscored']==4
    assert metrics['overlap']['rate']==0 and metrics['overlap']['denominator']==1
    assert metrics['human_reviewed']['rate']==0.5 and metrics['human_reviewed']['unscored']==4


def test_immutable_report_restart_replay_exports_and_independence_from_raw_files(setup,monkeypatch):
    client,app,base,review,settings,job,run,_,body=prepared(setup,monkeypatch)
    body['label']='=합성'
    saved=report(client,base,body);path=base+'/reports/'+saved['id']
    assert saved['report_sha256']==sha({key:value for key,value in saved.items() if key not in {'report_sha256','bytes'}})
    restarted=TestClient(create_app(settings))
    assert restarted.post(base+'/reports',headers=OWNER,json=body).json()==saved
    assert restarted.post(base+'/reports',headers=OWNER,json={**body,'label':'다른 내용'}).status_code==409
    assert restarted.get(path,headers=OWNER).json()==saved
    exported=restarted.get(path+'/export?format=json',headers=OWNER)
    assert exported.json()==saved and exported.headers['cache-control']=='no-store'
    csv_export=restarted.get(path+'/export?format=csv',headers=OWNER)
    row=next(csv.DictReader(io.StringIO(csv_export.text.lstrip('\ufeff'))))
    assert row['label']=="'=합성" and row['mode']=='mock' and row['metric']=='cer'
    raw=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json';offline=raw.with_suffix('.offline');raw.rename(offline)
    try:
        assert restarted.get(base+'/sources',headers=OWNER).status_code==404
        assert restarted.get(path,headers=OWNER).json()==saved
        assert restarted.post(base+'/reports',headers=OWNER,json=body).json()==saved
    finally:offline.rename(raw)
    segment=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,segment,text='후속 검토')[0].status_code==200
    assert client.get(path,headers=OWNER).json()==saved


def test_scope_permissions_archival_and_old_source_fingerprint(setup,monkeypatch):
    client,_,base,review,_,job,_,_,body=prepared(setup,monkeypatch)
    saved=report(client,base,body);path=base+'/reports/'+saved['id']
    for headers in (OTHER,ADMIN):
        assert client.get(path,headers=headers).status_code==404
        assert client.post(base+'/reports',headers=headers,json=body).status_code==404
    client.get('/api/v1/me',headers=OTHER)
    project='/api/v1/projects/'+job['project_id']
    shared=client.post(project+'/collaborators',headers=OWNER,json={'revision':1,'email':'local-other@example.invalid'}).json()
    assert client.get(path,headers=OTHER).status_code==200
    assert client.get(base+'/sources',headers=OTHER).json()['writable'] is False
    assert client.post(base+'/reports',headers=OTHER,json=body).status_code==404
    segment=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,segment,text='전사 버전 변경')[0].status_code==200
    assert client.post(base+'/reports',headers=OWNER,json={**body,'request_id':str(uuid4())}).status_code==409
    assert client.request('DELETE',project,headers=OWNER,json={'revision':shared['revision']}).status_code==200
    assert client.get(path,headers=OWNER).status_code==200
    assert client.post(base+'/reports',headers=OWNER,json=body).json()==saved
    assert client.post(base+'/reports',headers=OWNER,json={**body,'request_id':str(uuid4())}).status_code==409


def test_unavailable_review_and_incomplete_alignment_cannot_be_scored(setup,monkeypatch):
    client,_,base,_,_,_,_,sources,body=prepared(setup,monkeypatch,reviewed=False)
    assert sources['conditions']['assisted_review']['available'] is False
    response=client.post(base+'/preview',headers=OWNER,json=body)
    assert response.json()['conditions']['assisted_review']['metrics'] is None
    body['assessments']={'assisted_review':{'scores':{'u1':{'presence':'present'}}}}
    assert client.post(base+'/preview',headers=OWNER,json=body).status_code==409


@pytest.mark.parametrize('patch',[
    {'reference_checked':False},{'reference_kind':'researcher_supplied','reference_independent':False},
    {'consent':'student_data'}, {'label':' '}, {'units':[{'id':'same','text':'a'},{'id':'same','text':'b'}]},
    {'units':[{'id':str(i),'text':'가'*2000} for i in range(6)]},
    {'assessments':{'cloudflare':{'preprocessing_start':'2026-12-04T01:00:00','preprocessing_end':'2026-12-04T02:00:00','time_basis':'근거'}}},
])
def test_invalid_reference_acknowledgment_bounds_and_timezones_do_not_write(setup,monkeypatch,patch):
    client,app,base,_,_,_,_,_,body=prepared(setup,monkeypatch)
    before=deepcopy(app.state.repo.read())
    assert client.post(base+'/reports',headers=OWNER,json={**body,**patch}).status_code==422
    assert app.state.repo.read()==before


@pytest.mark.parametrize('scores',[
    {'unknown':{'presence':'missing'}},{'u1':{'negation':'error'}},{'u1':{'terms':['correct','error']}},{'u1':{'overlap':'error'}},
])
def test_undeclared_units_or_check_items_are_not_silently_counted(setup,monkeypatch,scores):
    client,_,base,_,_,_,_,_,body=prepared(setup,monkeypatch)
    body['assessments']={'cloudflare':{'scores':scores}}
    assert client.post(base+'/preview',headers=OWNER,json=body).status_code==422


def test_server_timing_links_match_condition_version_and_declared_total_window(setup,monkeypatch):
    client,app,base,_,_,_,_,_,body=prepared(setup,monkeypatch)
    timer=base.removesuffix('/evaluation')+'/study-sessions'
    clock=[1500.0];app.state.study.clock=lambda:clock[0]
    started=client.post(timer,headers=OWNER,json={'request_id':str(uuid4()),'condition':'cloudflare'}).json()
    clock[0]+=60
    completed=client.post(timer+'/'+started['id'],headers=OWNER,json={'request_id':str(uuid4()),'expected_revision':1,'action':'finish'}).json()
    assert completed['state']=='COMPLETED'
    body['assessments']={'cloudflare':{'timing_sessions':[{'id':completed['id'],'revision':completed['revision']}],
        'preprocessing_start':datetime.fromtimestamp(1490,timezone.utc).isoformat(),
        'preprocessing_end':datetime.fromtimestamp(1570,timezone.utc).isoformat(),'time_basis':'합성 수동 시각'}}
    saved=report(client,base,body)
    timing=saved['result']['conditions']['cloudflare']['timing']
    assert timing['review_active_ms']==60000 and timing['preprocessing_elapsed_ms']==80000
    assert timing['preprocessing_measurement']=='researcher_declared_interval'
    wrong=deepcopy(body);wrong['assessments']={'google':body['assessments']['cloudflare']}
    assert client.post(base+'/preview',headers=OWNER,json=wrong).status_code==409
    assert client.post(timer+'/'+started['id'],headers=OWNER,json={'request_id':str(uuid4()),'expected_revision':completed['revision'],'action':'exclude','reason':'합성 제외'}).status_code==200
    assert client.post(base+'/preview',headers=OWNER,json=body).status_code==409
    assert client.get(base+'/reports/'+saved['id'],headers=OWNER).json()==saved


def test_report_tampering_and_retention_inventory_account_for_reports(setup,monkeypatch):
    client,app,base,_,_,job,_,_,body=prepared(setup,monkeypatch)
    retention=base.split('/runs/')[0]+'/retention/preview'
    before=client.post(retention,headers=OWNER,json={'categories':['edit_history']}).json()
    saved=report(client,base,body)
    after=client.post(retention,headers=OWNER,json={'categories':['edit_history']}).json()
    assert after['artifacts']['edit_history']['metadata_records']==before['artifacts']['edit_history']['metadata_records']+1
    with app.state.repo.lock:
        data=app.state.repo.read();path=base.removeprefix('/api/v1/').removesuffix('/evaluation')+'/evaluation_reports/'+saved['id']
        data['retention_documents'][path]['result']['mode']='live';app.state.repo.write(data)
    assert client.get(base+'/reports/'+saved['id'],headers=OWNER).status_code==409


def test_report_pages_are_complete_scoped_and_expire_across_restart(setup,monkeypatch):
    client,_,base,_,settings,_,_,_,body=prepared(setup,monkeypatch)
    identifiers={report(client,base,{**body,'request_id':str(uuid4()),'label':f'합성 평가 {index}'})['id'] for index in range(23)}
    first=client.get(base+'/reports',headers=OWNER).json()
    assert len(first['items'])==20 and first['next_cursor']
    assert all('result' not in row and 'input' not in row for row in first['items'])
    second=client.get(base+'/reports',headers=OWNER,params={'cursor':first['next_cursor']}).json()
    assert len(second['items'])==3 and second['next_cursor'] is None
    assert {row['id'] for row in first['items']+second['items']}==identifiers
    other_base=base.rsplit('/',2)[0]+'/'+str(uuid4())+'/evaluation'
    assert client.get(other_base+'/reports',headers=OWNER,params={'cursor':first['next_cursor']}).status_code==409
    restarted=TestClient(create_app(settings))
    assert restarted.get(base+'/reports',headers=OWNER,params={'cursor':first['next_cursor']}).status_code==409
    assert len(restarted.get(base+'/reports',headers=OWNER).json()['items'])==20
