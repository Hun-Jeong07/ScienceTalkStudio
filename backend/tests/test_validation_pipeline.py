from copy import deepcopy
from uuid import uuid4
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import create_app
from app.services import validation_pipeline as module
from app.services.research_evaluation import sha
from test_uploads import OWNER,OTHER,ADMIN,setup
from test_demo_experience import demo
from test_review import completed,edit


def prepared(setup,monkeypatch):
    client,app,runs,settings,job,run,*_=demo(setup,monkeypatch)
    return client,app,f"{runs}/{run['id']}/validation",settings,job,run


def preview(client,base,body=None,headers=OWNER):
    response=client.post(base+'/preview',headers=headers,json=body or {})
    assert response.status_code==200,response.text
    return response.json()


def save(client,base,value,options=None,**changes):
    body={**(options or {}),'request_id':str(uuid4()),'label':'합성 통합 검증','source_fingerprint':value['result']['source_fingerprint'],
          'expected_result_sha256':value['result_sha256'],**changes}
    response=client.post(base+'/reports',headers=OWNER,json=body)
    assert response.status_code==201,response.text
    return response.json(),body


def test_mock_all_six_stages_are_explicit_and_no_vad_or_writes_or_external_calls(setup,monkeypatch):
    client,app,base,_,_,_=prepared(setup,monkeypatch)
    monkeypatch.setattr(module,'analyze_speech',lambda *a,**k:pytest.fail('Mock text must not receive real acoustic evidence'))
    before=deepcopy(app.state.repo.read())
    value=preview(client,base);result=value['result']
    assert len(result['units'])==6 and result['vad_reason']=='MOCK_TEXT_NOT_FROM_AUDIO'
    assert result['summary']['stages']['speech']['NOT_ANALYZED']==6
    assert result['summary']['stages']['terms']['NOT_ANALYZED']==6
    assert result['summary']['stages']['additional']['NOT_REQUESTED']==6
    assert result['stage_definitions'] == list(module.EIGHT_STAGES)
    assert all(list(row['pipeline_stages']) == list(module.EIGHT_STAGES) for row in result['units'])
    assert result['summary']['eight_stages']['providers']['PASS'] == 6
    assert result['summary']['human_confirmed']==0 and result['summary']['automatic_candidates']==0
    assert result['external_asr_calls']==0 and not result['official_curriculum_verified']
    assert all(list(row['stages'])==list(module.STAGES) for row in result['units'])
    assert app.state.repo.read()==before


def test_save_replay_restart_frozen_read_export_without_asr_and_tamper_detection(setup,monkeypatch):
    client,app,base,settings,job,run=prepared(setup,monkeypatch)
    value=preview(client,base);saved,body=save(client,base,value)
    assert saved['result']==value['result'] and saved['read_only']
    assert sha({k:v for k,v in saved.items() if k not in {'report_sha256','bytes'}})==saved['report_sha256']
    restarted=TestClient(create_app(settings));url=base+'/reports/'+saved['id']
    assert restarted.get(url,headers=OWNER).json()==saved
    assert restarted.post(base+'/reports',headers=OWNER,json=body).json()==saved
    assert restarted.post(base+'/reports',headers=OWNER,json={**body,'label':'다른 내용'}).status_code==409
    raw=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json';offline=raw.with_suffix('.offline');raw.rename(offline)
    try:
        assert restarted.get(url,headers=OWNER).json()==saved
        assert restarted.get(url+'/export?format=json',headers=OWNER).json()==saved
        assert restarted.get(url+'/export?format=csv',headers=OWNER).status_code==200
        assert restarted.post(base+'/reports',headers=OWNER,json=body).json()==saved
    finally: offline.rename(raw)
    path=base.removeprefix('/api/v1/').removesuffix('/validation')+'/validation_reports/'+saved['id']
    with app.state.repo.lock:
        data=app.state.repo.read();data['retention_documents'][path]['result']['mode']='live';app.state.repo.write(data)
    assert client.get(url,headers=OWNER).status_code==409


def test_selected_saved_context_keeps_other_units_frozen_and_rejects_source_changes(setup,monkeypatch):
    client,app,base,_,_,_=prepared(setup,monkeypatch)
    first,_=save(client,base,preview(client,base));units=first['result']['units']
    options={'parent_report_id':first['id'],'selected_units':[units[1]['id'],units[3]['id']]}
    monkeypatch.setattr(module,'analyze_speech',lambda *a,**k:pytest.fail('Selected context must reuse acoustic evidence'))
    value=preview(client,base,options)
    for before,after in zip(units,value['result']['units']):
        if before['id'] in options['selected_units']:
            extra=after['stages']['additional'];assert extra['method']=='saved-neighbor-word-distance-v1'
            assert extra['neighbor_ids'] and extra['pairs'] and extra['independent_evidence_added'] is False
        else: assert before==after
    saved,_=save(client,base,value,options)
    assert saved['result']['parent_report_id']==first['id'] and client.get(base+'/reports/'+first['id'],headers=OWNER).json()==first
    review=base.removesuffix('/validation')+'/transcript';part=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,part,text='후속 연구자 수정')[0].status_code==200
    assert client.post(base+'/preview',headers=OWNER,json=options).status_code==409
    assert client.get(base+'/reports/'+saved['id'],headers=OWNER).json()==saved


def test_stale_preview_hash_and_saved_review_versions_cannot_be_silently_saved(setup,monkeypatch):
    client,app,base,_,_,_=prepared(setup,monkeypatch);value=preview(client,base)
    body={'request_id':str(uuid4()),'source_fingerprint':value['result']['source_fingerprint'],'expected_result_sha256':'f'*64}
    assert client.post(base+'/reports',headers=OWNER,json=body).status_code==409
    body['expected_result_sha256']=value['result_sha256']
    review=base.removesuffix('/validation')+'/transcript';part=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,part,text=part['text'])[0].status_code==200
    assert client.post(base+'/reports',headers=OWNER,json=body).status_code==409
    fresh=preview(client,base)
    assert fresh['result']['summary']['human_confirmed']==1
    assert fresh['result']['units'][0]['stages']['human']['reasons']==['HUMAN_CONFIRMED']


def test_current_owner_shared_read_archival_and_approval_boundaries(setup,monkeypatch):
    client,app,base,_,job,_=prepared(setup,monkeypatch);value=preview(client,base);saved,body=save(client,base,value);url=base+'/reports/'+saved['id']
    assert client.get(url,headers=OTHER).status_code==404 and client.get(url,headers=ADMIN).status_code==404
    client.get('/api/v1/me',headers=OTHER);project='/api/v1/projects/'+job['project_id']
    shared=client.post(project+'/collaborators',headers=OWNER,json={'revision':1,'email':'local-other@example.invalid'}).json()
    assert client.get(url,headers=OTHER).json()==saved
    assert preview(client,base,headers=OTHER)['writable'] is False
    assert client.post(base+'/reports',headers=OTHER,json=body).status_code==404
    assert client.request('DELETE',project,headers=OWNER,json={'revision':shared['revision']}).status_code==200
    assert client.get(url,headers=OWNER).json()==saved
    assert client.post(base+'/reports',headers=OWNER,json=body).status_code==201
    assert client.post(base+'/reports',headers=OWNER,json={**body,'request_id':str(uuid4())}).status_code==409


def synthetic_comparison():
    segments=[{'id':'v1','start_ms':100,'end_ms':500,'status':'AGREED','auto_pass':True,'flags':[],
        'candidates':[{'provider':key,'text':'질량 3 kg은 아니야.','segments':[{'id':'s1','speaker_id':'speakerA'}]} for key in ('cloudflare','google','openrouter')]}]
    return {'segments':segments}


def test_vad_gap_union_incomplete_times_and_metadata_not_human_truth():
    comparison=synthetic_comparison();catalog={'terms':[{'term':'질량'}]};vad={'intervals':[[0,1000]]}
    rows=module.classify(comparison,None,catalog,vad,None);summary=module.summarize(rows)
    assert [(r['start_ms'],r['end_ms']) for r in rows if r['kind']=='vad_gap']==[(500,1000)]
    assert next(r for r in rows if r['id']=='v1')['automatic_candidate']
    assert summary['human_confirmed']==0 and summary['needs_review']==2
    assert summary['stages']['terms']['pass_rate']==1 and summary['stages']['terms']['denominator']==1
    assert summary['cumulative'][-1]['passed']==1 and summary['cumulative'][-1]['total']==2
    assert list(module.subtract([0,1000],module.union([[100,300],[250,600],[800,1200]])))==[[0,100],[600,800]]
    comparison['segments'][0]['flags']=['COARSE_TIMESTAMPS']
    rows=module.classify(comparison,None,catalog,vad,None)
    assert next(r for r in rows if r['id']=='v1')['stages']['speech']['status']=='NOT_ANALYZED'
    assert [(r['start_ms'],r['end_ms']) for r in rows if r['kind']=='vad_gap']==[(0,1000)]


def test_term_presence_is_not_error_but_disagreement_near_term_has_priority():
    comparison=synthetic_comparison();catalog={'terms':[{'term':'질량'}]}
    rows=module.classify(comparison,None,catalog,None,'VAD_NOT_REQUESTED')
    assert rows[0]['stages']['terms']['status']=='PASS'
    comparison['segments'][0].update(status='DISAGREEMENT',auto_pass=False,flags=['NEGATION_DIFFERENCE'])
    comparison['segments'][0]['candidates'][1]['text']='질량 3 kg이야.'
    rows=module.classify(comparison,None,catalog,None,'VAD_NOT_REQUESTED');module.summarize(rows)
    assert rows[0]['stages']['terms']['reasons']==['TERM_NEAR_DISAGREEMENT'] and rows[0]['priority_score']==90
    assert comparison['segments'][0]['candidates'][0]['text']=='질량 3 kg은 아니야.'


@pytest.mark.parametrize('body',[
    {'perform_vad':'false'},{'vad_mode':True},{'vad_mode':4},{'selected_units':['v1']},
    {'parent_report_id':str(uuid4())},{'parent_report_id':str(uuid4()),'selected_units':['v1','v1']},
    {'parent_report_id':str(uuid4()),'selected_units':['../bad']},
])
def test_strict_inputs_do_not_mutate_records(setup,monkeypatch,body):
    client,app,base,_,_,_=prepared(setup,monkeypatch);before=app.state.repo.read()
    assert client.post(base+'/preview',headers=OWNER,json=body).status_code==422
    assert app.state.repo.read()==before


def test_real_local_vad_on_synthetic_audio_stays_local_and_honors_disable(setup,monkeypatch):
    client,app,review,_,job,run=completed(setup,monkeypatch)
    base=review.removesuffix('/transcript')+'/validation'
    before=deepcopy(app.state.repo.read())
    original=(app.state.jobs.storage.folder(job['id'])/'original.audio').read_bytes()
    value=preview(client,base)
    assert value['result']['mode']=='live' and value['result']['vad']['engine']['name']=='WebRTC VAD'
    assert value['result']['vad']['interval_count']==0 and value['result']['vad_reason'] is None
    assert value['result']['units'][0]['stages']['speech']['reasons']==['NO_VAD_SUPPORT_NOT_PROOF_OF_SILENCE']
    assert app.state.repo.read()==before
    assert (app.state.jobs.storage.folder(job['id'])/'original.audio').read_bytes()==original
    monkeypatch.setattr(module,'analyze_speech',lambda *a,**k:pytest.fail('VAD was explicitly disabled'))
    assert preview(client,base,{'perform_vad':False})['result']['vad_reason']=='VAD_NOT_REQUESTED'


@pytest.mark.parametrize('status,reason',[(404,'ORIGINAL_AUDIO_UNAVAILABLE'),(422,'VAD_ANALYSIS_FAILED'),(429,'VAD_BUSY'),(503,'VAD_ENGINE_UNAVAILABLE'),(504,'VAD_TIMEOUT')])
def test_missing_acoustic_evidence_is_not_a_pass_and_integrity_conflict_is_not_hidden(setup,monkeypatch,status,reason):
    client,_,review,_,_,_=completed(setup,monkeypatch);base=review.removesuffix('/transcript')+'/validation'
    def unavailable(*a,**k):raise HTTPException(status,'test fixture')
    monkeypatch.setattr(module,'analyze_speech',unavailable)
    value=preview(client,base)
    assert value['result']['vad'] is None and value['result']['vad_reason']==reason
    assert value['result']['summary']['stages']['speech']['denominator']==0
    def mismatch(*a,**k):raise HTTPException(409,'test fixture source mismatch')
    monkeypatch.setattr(module,'analyze_speech',mismatch)
    assert client.post(base+'/preview',headers=OWNER,json={}).status_code==409


def test_catalog_version_drift_and_reports_are_included_in_retention(setup,monkeypatch):
    from test_science_terms import imported,payload
    client,_,base,_,_,_=prepared(setup,monkeypatch)
    old=preview(client,base);saved,_=save(client,base,old)
    imported(client,payload([{'term':'질량'}]))
    value=preview(client,base)
    assert value['result']['capture']['catalog']['revision']==1
    assert value['result']['summary']['stages']['terms']['denominator']>0
    assert value['result']['official_curriculum_verified'] is False
    assert client.post(base+'/preview',headers=OWNER,json={'parent_report_id':saved['id'],'selected_units':['v1']}).status_code==409
    retention=base.split('/runs/')[0]+'/retention/preview'
    before=client.post(retention,headers=OWNER,json={'categories':['edit_history']}).json()
    save(client,base,value)
    after=client.post(retention,headers=OWNER,json={'categories':['edit_history']}).json()
    assert after['artifacts']['edit_history']['metadata_records']==before['artifacts']['edit_history']['metadata_records']+1
    assert after['fingerprint']!=before['fingerprint']


def test_gap_links_saved_manual_confirmation_but_retains_automatic_omission_risk():
    part={'id':'manual1','start_ms':500,'end_ms':1000,'timestamp_source':'manual','text':'연구자가 추가한 말',
          'original_text':'','source_segment_ids':[],'status':'REVIEWED','reviewed_by':'researcher','manually_added':True}
    rows=module.classify(synthetic_comparison(),{'segments':[part]},{'terms':[]},{'intervals':[[500,1000]]},None)
    summary=module.summarize(rows)
    gap=next(row for row in rows if row['kind']=='vad_gap')
    assert gap['review_ids']==['manual1'] and gap['human_confirmed']
    assert gap['stages']['human']['reasons']==['HUMAN_MODIFIED'] and not gap['automatic_candidate']
    assert summary['human_confirmed']==1 and len(rows)==2
    part['end_ms']=800
    rows=module.classify(synthetic_comparison(),{'segments':[part]},{'terms':[]},{'intervals':[[500,1000]]},None)
    assert next(row for row in rows if row['kind']=='vad_gap')['stages']['human']['status']=='HOLD'


def test_no_partial_save_on_size_limit_and_unknown_selection(setup,monkeypatch):
    client,app,base,_,_,_=prepared(setup,monkeypatch)
    value=preview(client,base);saved,_=save(client,base,value)
    assert client.post(base+'/preview',headers=OWNER,json={'parent_report_id':saved['id'],'selected_units':['v999']}).status_code==409
    parent=deepcopy(saved)
    parent['result']['units'][0]['candidates'][0]['text']='가'*300000
    monkeypatch.setattr(app.state.pipeline,'get',lambda *a:parent)
    before=deepcopy(app.state.repo.read())
    response=client.post(base+'/preview',headers=OWNER,json={'parent_report_id':saved['id'],'selected_units':['v1']})
    assert response.status_code==413 and app.state.repo.read()==before
