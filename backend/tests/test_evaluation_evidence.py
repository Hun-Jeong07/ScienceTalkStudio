from copy import deepcopy
import hashlib,io,json,zipfile
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_uploads import OWNER,OTHER,setup
from test_research_evaluation import prepared,report


def linked(setup,monkeypatch):
    client,app,base,review,settings,job,run,_,body=prepared(setup,monkeypatch)
    pipeline=base.removesuffix('/evaluation')+'/validation'
    preview=client.post(pipeline+'/preview',headers=OWNER,json={}).json()
    stored=client.post(pipeline+'/reports',headers=OWNER,json={'request_id':str(uuid4()),'source_fingerprint':preview['result']['source_fingerprint'],'expected_result_sha256':preview['result_sha256']})
    assert stored.status_code==201,stored.text
    evidence=stored.json()
    sources=client.get(base+'/sources',headers=OWNER,params={'validation_report_id':evidence['id']})
    assert sources.status_code==200,sources.text
    body.update(validation_report_id=evidence['id'],source_fingerprint=sources.json()['source_fingerprint'])
    return client,app,base,settings,body,evidence,job,run


def test_linked_copy_is_atomic_self_contained_and_zip_hashes_match(setup,monkeypatch):
    client,app,base,settings,body,evidence,job,run=linked(setup,monkeypatch)
    retention=base.split('/runs/')[0]+'/retention/preview'
    before=client.post(retention,headers=OWNER,json={'categories':['edit_history']}).json()
    saved=report(client,base,body);url=base+'/reports/'+saved['id']
    assert saved['result']['capture']['validation_report']['id']==evidence['id']
    assert saved['result']['conditions']['assisted_review']['available']
    assert saved['result']['five_condition_design_complete'] is False and saved['result']['improvement_claim_allowed'] is False
    after=client.post(retention,headers=OWNER,json={'categories':['edit_history']}).json()
    assert after['artifacts']['edit_history']['metadata_records']==before['artifacts']['edit_history']['metadata_records']+2
    assert after['complete']
    parent=base.removeprefix('/api/v1/').removesuffix('/evaluation')+'/validation_reports/'+evidence['id']
    with app.state.repo.lock:
        data=app.state.repo.read();del data['retention_documents'][parent];app.state.repo.write(data)
    raw=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json';offline=raw.with_suffix('.offline');raw.rename(offline)
    try:
        restarted=TestClient(create_app(settings))
        assert restarted.get(url,headers=OWNER).json()==saved
        assert restarted.post(base+'/reports',headers=OWNER,json=body).json()==saved
        assert restarted.get(url+'/validation-evidence',headers=OWNER).json()==evidence
        assert restarted.get(url+'/export?format=evidence',headers=OWNER).json()==evidence
        output=restarted.get(url+'/export?format=zip',headers=OWNER)
        assert output.status_code==200 and output.headers['content-type']=='application/zip'
        with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
            assert set(archive.namelist())=={'evaluation.json','validation.json','manifest.json'}
            manifest=json.loads(archive.read('manifest.json'))
            for name,value in manifest['files'].items():
                content=archive.read(name);assert len(content)==value['bytes'] and hashlib.sha256(content).hexdigest()==value['sha256']
            assert json.loads(archive.read('evaluation.json'))==saved
            assert json.loads(archive.read('validation.json'))==evidence
    finally:offline.rename(raw)


def test_old_unlinked_requests_preserve_fingerprints_and_zip_without_evidence(setup,monkeypatch):
    client,_,base,_,settings,_,_,_,body=prepared(setup,monkeypatch)
    saved=report(client,base,body)
    assert 'validation_report_id' not in saved['input'] and 'validation_evidence_sha256' not in saved
    restarted=TestClient(create_app(settings))
    assert restarted.post(base+'/reports',headers=OWNER,json={**body,'validation_report_id':None}).json()==saved
    url=base+'/reports/'+saved['id']
    assert restarted.get(url+'/validation-evidence',headers=OWNER).status_code==404
    with zipfile.ZipFile(io.BytesIO(restarted.get(url+'/export?format=zip',headers=OWNER).content)) as archive:
        assert set(archive.namelist())=={'evaluation.json','manifest.json'}


def test_mismatched_source_reference_or_review_and_invalid_report_are_rejected(setup,monkeypatch):
    from test_review import edit
    client,app,base,_,body,evidence,_,_=linked(setup,monkeypatch)
    assert client.get(base+'/sources',headers=OWNER,params={'validation_report_id':str(uuid4())}).status_code==404
    assert client.get(base+'/sources',headers=OTHER,params={'validation_report_id':evidence['id']}).status_code==404
    review=base.removesuffix('/evaluation')+'/transcript'
    part=client.get(review,headers=OWNER).json()['segments'][0]
    assert edit(client,review,part,text='후속 수정')[0].status_code==200
    assert client.get(base+'/sources',headers=OWNER,params={'validation_report_id':evidence['id']}).status_code==409
    assert client.post(base+'/reports',headers=OWNER,json=body).status_code==409


@pytest.mark.parametrize('missing',[True,False])
def test_evidence_corruption_or_loss_is_detected_and_retention_marks_missing(setup,monkeypatch,missing):
    client,app,base,_,body,_,_,_=linked(setup,monkeypatch);saved=report(client,base,body)
    path=base.removeprefix('/api/v1/').removesuffix('/evaluation')+'/evaluation_reports/'+saved['id']+'/evidence/validation'
    with app.state.repo.lock:
        data=app.state.repo.read()
        if missing:del data['retention_documents'][path]
        else:data['retention_documents'][path]['report']['label']='위조'
        app.state.repo.write(data)
    url=base+'/reports/'+saved['id']
    assert client.get(url,headers=OWNER).status_code==409
    assert client.get(url+'/export?format=zip',headers=OWNER).status_code==409
    if missing:assert client.post(base.split('/runs/')[0]+'/retention/preview',headers=OWNER,json={'categories':['edit_history']}).json()['complete'] is False
