import hashlib
import csv
import io
import json
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.providers.contracts import normalize
from app.services.overlap_duplicates import detect, suffix_prefix
from test_uploads import OWNER, OTHER, ADMIN, setup
from test_cloudflare_runs import prepare, process_runs, submit
from test_asr_plan import vad, selected
from test_review import edit
from test_review_undo import undo
from test_review_redo import redo


def fixture(setup, monkeypatch, partial=False):
    client, app, path, settings, job = prepare(setup, 31)
    plan = vad(client, path)['segmentation_plan']; count = []
    def caller(audio):
        index = len(count); count.append(1); piece = plan['chunks'][index]
        text = ('앞 설명 아니야 3 kg' if index == 0 else '아니야 3 kg 뒤 설명') if partial else '아니야 3 kg'
        segments = [{'text': text, 'start': (piece['end_ms']-piece['start_ms']-200)/1000 if index == 0 else 0,
                     'end': (piece['end_ms']-piece['start_ms'])/1000 if index == 0 else 0.2}]
        if index == 0: segments.insert(0, {'text': '별도 발화', 'start': 1, 'end': 2})
        raw = {'success': True, 'result': {'text': '\n'.join(s['text'] for s in segments), 'segments': segments}}
        return raw, normalize('cloudflare', 'offline-only', raw)
    monkeypatch.setattr(app.state.transcription.live, 'call', caller)
    run = submit(client, path, **selected(plan))[0].json(); process_runs(app)
    return client, app, f"{path}/{run['id']}/transcript", settings, job, run


def listing(client, path):
    result = client.get(path+'/duplicates', headers=OWNER)
    assert result.status_code == 200, result.text
    return result.json()


def body(report, side='right'):
    item = report['items'][0]
    return {'request_id': str(uuid4()), 'structure_revision': report['structure_revision'], 'result_sha256': report['result_sha256'],
            'candidate_id': item['candidate_id'], 'remove_from': side, 'left_revision': item['left']['revision'], 'right_revision': item['right']['revision']}


def resolve(client, path, report, side='right'):
    payload=body(report,side); result=client.post(path+'/duplicates/resolve',headers=OWNER,json=payload)
    assert result.status_code==200,result.text
    return result.json()['transcript'],payload


def restore_body(report):
    item=report['excluded'][0]
    return {'request_id':str(uuid4()),'structure_revision':report['structure_revision'],'result_sha256':report['result_sha256'],
            'segment_id':item['segment']['id'],'revision':item['segment']['revision'],'exclusion_event_id':item['exclusion_event_id'],
            'segment_revisions':report['segment_revisions']}


def restore(client,path,report):
    payload=restore_body(report);result=client.post(path+'/duplicates/restore',headers=OWNER,json=payload)
    assert result.status_code==200,result.text
    return result.json()['transcript'],payload


def test_detector_exact_partial_and_unicode_are_verbatim_with_linear_border():
    assert suffix_prefix('앞🙂 아니 3 kg','🙂 아니 3 kg 뒤')==len('🙂 아니 3 kg')
    assert suffix_prefix('aaaaa','aaaab')==4
    def candidate(a,b):
        return detect([{'piece':{'start_ms':0,'end_ms':30000},'segments':[{'id':'a','text':a,'start_ms':29800,'end_ms':30000}]},
                       {'piece':{'start_ms':29800,'end_ms':59000},'segments':[{'id':'b','text':b,'start_ms':29800,'end_ms':30000}]}])
    item=candidate('앞🙂 아니 3 kg','🙂 아니 3 kg 뒤')[0]
    assert item['matched_text']=='🙂 아니 3 kg' and item['reason']=='verbatim_suffix_prefix'
    assert item['left_span']==[1,len('앞🙂 아니 3 kg')] and item['right_span']==[0,len('🙂 아니 3 kg')]
    assert candidate('아니 3 kg','아니 3kg')==[]
    assert candidate('아니 3 kg','아니 4 kg')==[]
    assert candidate('앞 말 가','가 뒤 말')==[]
    assert candidate('앞 **','** 뒤')==[]
    assert candidate('x'*5001,'x'*5001)==[]
    assert candidate('가','가')[0]['matched_text']=='가'


@pytest.mark.parametrize('partial,side',[(False,'left'),(False,'right'),(True,'left'),(True,'right')])
def test_decision_preserves_sources_history_exports_restart_and_undo_redo(setup,monkeypatch,partial,side):
    client,app,path,settings,job,run=fixture(setup,monkeypatch,partial)
    report=listing(client,path);assert len(report['items'])==1 and report['excluded']==[]
    assert report['algorithm_version']==2 and not report['automatically_removed']
    original=client.get(path,headers=OWNER).json();target=report['items'][0][side];other=report['items'][0]['left' if side=='right' else 'right']
    files=[app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json',app.state.jobs.storage.folder(job['id'])/'original.audio']
    hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in files]
    assert app.state.review.repo.snapshot(run)==({}, {})
    current,payload=resolve(client,path,report,side)
    assert target['id'] not in {s['id'] for s in current['segments']}
    assert next(s for s in current['segments'] if s['id']==other['id'])==other
    if partial:
        replacement=next(s for s in current['segments'] if s['id'].startswith('edit-'))
        assert replacement['text']==report['items'][0][side+'_after_text'] and replacement['status']=='NEEDS_REVIEW'
        assert replacement['source_segment_ids']==[target['id']] and replacement['original_text']==target['original_text']
        assert (replacement['start_ms'],replacement['end_ms'])==(target['start_ms'],target['end_ms'])
    else: assert len(current['segments'])==2
    assert client.post(path+'/duplicates/resolve',headers=OWNER,json=payload).json()['transcript']==current
    assert TestClient(create_app(settings)).get(path,headers=OWNER).json()==current
    exported=client.get(path+'/export?format=json',headers=OWNER).json()
    event=next(e for e in exported['edits'] if e.get('operation')=='DEDUPLICATE')
    assert event['duplicate_evidence']['matched_text']=='아니야 3 kg' and event['before_segments'][0]['text']==target['text']
    rows=list(csv.DictReader(io.StringIO(client.get(path+'/export?format=csv',headers=OWNER).text.lstrip('\ufeff'))))
    assert target['id'] not in [row['segment_id'] for row in rows]
    undone,_=undo(client,path,current);assert [s['text'] for s in undone['segments']]==[s['text'] for s in original['segments']]
    redone,_=redo(client,path,undone);assert [s['text'] for s in redone['segments']]==[s['text'] for s in current['segments']]
    restored,restore_payload=restore(client,path,listing(client,path))
    assert [s['text'] for s in restored['segments']]==[s['text'] for s in original['segments']]
    assert client.post(path+'/duplicates/restore',headers=OWNER,json=restore_payload).json()['transcript']==restored
    undo_restore,_=undo(client,path,restored);assert [s['text'] for s in undo_restore['segments']]==[s['text'] for s in current['segments']]
    again,_=redo(client,path,undo_restore);assert [s['text'] for s in again['segments']]==[s['text'] for s in original['segments']]
    undo_again,_=undo(client,path,again)
    restored_again,_=restore(client,path,listing(client,path));assert [s['text'] for s in restored_again['segments']]==[s['text'] for s in original['segments']]
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in files]==hashes
    assert app.state.transcription.repo.get(job['project_id'],job['id'],run['id'])['external_asr_calls']==2


def test_selective_restore_after_unrelated_edits_and_modified_replacement_blocks(setup,monkeypatch):
    client,app,path,_,_,run=fixture(setup,monkeypatch,True)
    current,_=resolve(client,path,listing(client,path));unrelated=current['segments'][0]
    assert edit(client,path,unrelated,text='별도 발화 수정')[0].status_code==200
    report=listing(client,path);assert report['excluded'][0]['can_restore']
    replacement=next(s for s in current['segments'] if s['id'].startswith('edit-'))
    assert edit(client,path,replacement,text='연구자가 추가로 수정')[0].status_code==200
    report=listing(client,path);assert not report['excluded'][0]['can_restore']
    assert client.post(path+'/duplicates/restore',headers=OWNER,json=restore_body(report)).status_code==409
    assert next(s for s in client.get(path,headers=OWNER).json()['segments'] if s['id']==replacement['id'])['text']=='연구자가 추가로 수정'


@pytest.mark.parametrize('change',['left_revision','structure_revision','result_sha256','candidate_id'])
def test_stale_decisions_never_modify_any_record(setup,monkeypatch,change):
    client,app,path,_,_,run=fixture(setup,monkeypatch)
    report=listing(client,path);payload=body(report);payload[change]=99 if change.endswith('revision') else 'f'*64
    before=app.state.review.repo.snapshot(run)
    assert client.post(path+'/duplicates/resolve',headers=OWNER,json=payload).status_code==409
    assert app.state.review.repo.snapshot(run)==before


def test_modified_source_is_not_silently_deduplicated_and_manual_delete_guard_stays(setup,monkeypatch):
    client,_,path,_,_,_=fixture(setup,monkeypatch)
    report=listing(client,path);candidate=report['items'][0]
    assert edit(client,path,candidate['left'],text='아니야 4 kg')[0].status_code==200
    changed=listing(client,path);assert not changed['items'][0]['can_resolve']
    assert client.post(path+'/duplicates/resolve',headers=OWNER,json=body(changed)).status_code==409
    target=changed['items'][0]['right']
    assert client.post(path+'/delete',headers=OWNER,json={'request_id':str(uuid4()),'structure_revision':0,'segment_id':target['id'],'revision':target['revision']}).status_code==422


def test_resolve_permissions_strict_payload_and_request_id_reuse(setup,monkeypatch):
    client,_,path,_,_,_=fixture(setup,monkeypatch)
    report=listing(client,path);payload=body(report)
    assert client.get(path+'/duplicates').status_code==401
    for outsider in (OTHER,ADMIN):
        assert client.get(path+'/duplicates',headers=outsider).status_code==404
        assert client.post(path+'/duplicates/resolve',headers=outsider,json=payload).status_code==404
    for field,value in [('left_revision',True),('right_revision','1'),('remove_from','auto'),('candidate_id','bad'),('text','injected')]:
        assert client.post(path+'/duplicates/resolve',headers=OWNER,json={**payload,field:value}).status_code==422
    current,used_payload=resolve(client,path,report)
    assert client.post(path+'/duplicates/restore',headers=OWNER,json={**restore_body(listing(client,path)),'request_id':used_payload['request_id']}).status_code==409


def test_two_concurrent_decisions_have_one_effect_and_exact_audit(setup,monkeypatch):
    client,app,path,_,_,run=fixture(setup,monkeypatch)
    payload=body(listing(client,path))
    with ThreadPoolExecutor(2) as pool:
        statuses=list(pool.map(lambda _:client.post(path+'/duplicates/resolve',headers=OWNER,json={**payload,'request_id':str(uuid4())}).status_code,range(2)))
    assert sorted(statuses)==[200,409]
    assert len([e for e in client.get(path+'/history',headers=OWNER).json()['items'] if e.get('operation')=='DEDUPLICATE'])==1


def test_detector_reports_all_limits_and_character_budget_is_deterministic(monkeypatch):
    from app.services import overlap_duplicates as module
    def chunk(index, text, count=1):
        return {'piece':{'start_ms':index*100,'end_ms':1000+index*100},
                'segments':[{'id':f'c{index}:{i}','start_ms':index*100,'end_ms':1000+index*100,'text':text} for i in range(count)]}
    monkeypatch.setattr(module,'CHARACTER_BUDGET',20)
    report=module.detect([chunk(0,'abcdefghij'),chunk(1,'abcdefghij'),chunk(2,'abcdefghij')],True)
    assert report['characters_scanned']==20 and report['comparisons']==1 and report['limited_reasons']==['scan_budget']
    assert report==module.detect([chunk(0,'abcdefghij'),chunk(1,'abcdefghij'),chunk(2,'abcdefghij')],True)
    report=module.detect([chunk(0,'x'*5001),chunk(1,'x'*5001)],True)
    assert report['items']==[] and 'segment_characters' in report['limited_reasons']
    report=module.detect([chunk(0,'한',21),chunk(1,'한',21)],True)
    assert 'boundary_segments' in report['limited_reasons']
    monkeypatch.setattr(module,'CHARACTER_BUDGET',2_000_000)
    report=module.detect([chunk(i,'한',20) for i in range(5)],True)
    assert len(report['items'])==1000 and report['limited_reasons']==['candidates']
    report=module.detect([chunk(i,f'x{i}y',20) for i in range(30)],True)
    assert report['comparisons']==10000 and report['limited_reasons']==['scan_budget']
    legacy=module.from_envelope({'raw':{'success':True},'transcript':{'segments':[]}},True)
    assert legacy['items']==[] and legacy['limited_reasons']==['source_has_no_supported_chunks']



def test_transaction_checks_kept_utterance_even_when_structure_revision_did_not_change(setup,monkeypatch):
    client,app,path,_,_,run=fixture(setup,monkeypatch)
    report=listing(client,path);payload=body(report)
    original=app.state.review.repo.restructure
    def edit_between(*args,**kwargs):
        assert edit(client,path,report['items'][0]['left'],text='다른 창의 수정')[0].status_code==200
        return original(*args,**kwargs)
    monkeypatch.setattr(app.state.review.repo,'restructure',edit_between)
    assert client.post(path+'/duplicates/resolve',headers=OWNER,json=payload).status_code==409
    current=client.get(path,headers=OWNER).json()
    assert current['structure_revision']==0 and len(current['segments'])==3
    assert current['segments'][1]['text']=='다른 창의 수정' and listing(client,path)['excluded']==[]


def test_selective_restore_repositions_collision_and_preserves_intervening_addition(setup,monkeypatch):
    client,_,path,_,_,_=fixture(setup,monkeypatch)
    current,_=resolve(client,path,listing(client,path))
    inserted=client.post(path+'/insert',headers=OWNER,json={'request_id':str(uuid4()),'structure_revision':current['structure_revision'],
        'segment_revisions':{s['id']:s['revision'] for s in current['segments']},'text':'나중에 추가한 발화','speaker':'B','start_ms':30000,'end_ms':30500})
    assert inserted.status_code==200,inserted.text
    added=inserted.json()['transcript']['segments'][-1]
    report=listing(client,path);stale=restore_body(report)
    assert client.patch(path+'/segments/'+added['id'],headers=OWNER,json={'request_id':str(uuid4()),'revision':added['revision'],'text':added['text'],'speaker':'수정 화자','status':'REVIEWED'}).status_code==200
    assert client.post(path+'/duplicates/restore',headers=OWNER,json=stale).status_code==409
    restored,_=restore(client,path,listing(client,path))
    assert len(restored['segments'])==4 and next(s for s in restored['segments'] if s['id']==added['id'])['speaker']=='수정 화자'
    keys=[s['order_key'] for s in restored['segments']]
    assert keys==sorted(keys) and len({tuple(k) for k in keys})==4


def test_duplicate_read_uses_existing_analysis_throttle_without_writes(setup,monkeypatch):
    from app.security.request_limits import RequestLimits
    client,app,path,_,_,run=fixture(setup,monkeypatch)
    endpoint='/api/v1/admin/operations/policy'
    policy=client.get(endpoint,headers=ADMIN).json()
    saved=client.put(endpoint,headers=ADMIN,json={'request_id':str(uuid4()),'expected_revision':policy['revision'],'policy':{**policy['policy'],'analysis_per_minute':1},'reason':'합성 분석 요청 한도 검증'})
    assert saved.status_code==200,saved.text
    app.state.request_limits=RequestLimits(app.state.operations)
    before=app.state.review.repo.snapshot(run)
    assert client.get(path+'/duplicates',headers=OWNER).status_code==200
    limited=client.get(path+'/duplicates',headers=OWNER)
    assert limited.status_code==429 and limited.headers['retry-after']=='60'
    assert app.state.review.repo.snapshot(run)==before
