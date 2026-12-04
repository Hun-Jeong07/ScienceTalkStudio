"""Run inside an isolated disposable container; only generated silence and mock ASR."""
import hashlib
import io
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError,URLError
from urllib.request import Request,urlopen
from uuid import uuid4
import wave
import zipfile

BASE='http://127.0.0.1:8080'
TOKEN='mock-researcher'  # Public development fixture, not a credential.
STATE=Path('/service/.local/container-acceptance.json')


def request(method,path,body=None,token=TOKEN,expected=200):
    binary=isinstance(body,bytes)
    headers={'Authorization':'Bearer '+token}
    if body is not None:
        headers['Content-Type']='application/octet-stream' if binary else 'application/json'
    data=body if binary else json.dumps(body).encode('utf-8') if body is not None else None
    try:
        with urlopen(Request(BASE+path,data=data,headers=headers,method=method),timeout=20) as response:
            status=response.status;content=response.read();kind=response.headers.get('Content-Type','')
    except HTTPError as error:
        status=error.code;content=error.read();kind=error.headers.get('Content-Type','')
    if status!=expected: raise AssertionError(f'{method} {path}: expected {expected}, got {status}')
    return json.loads(content) if kind.startswith('application/json') else content


def ready():
    deadline=time.monotonic()+45
    while True:
        try:
            value=request('GET','/health')
            assert value['mode']=='mock' and value['auth_mode']=='mock'
            return value
        except (URLError,TimeoutError):
            if time.monotonic()>deadline: raise
            time.sleep(.5)


def wait(path,terminal):
    deadline=time.monotonic()+45
    while True:
        value=request('GET',path)
        if value['status'] in terminal: return value
        if time.monotonic()>deadline: raise AssertionError('Synthetic container job did not finish')
        time.sleep(.25)


def checked_zip(path,report):
    content=request('GET',path+'/export?format=zip')
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert set(archive.namelist())=={'evaluation.json','validation.json','manifest.json'}
        assert json.loads(archive.read('evaluation.json'))==report
        manifest=json.loads(archive.read('manifest.json'))
        for name,value in manifest['files'].items():
            body=archive.read(name)
            assert len(body)==value['bytes'] and hashlib.sha256(body).hexdigest()==value['sha256']


def create():
    health=ready()
    project=request('POST','/api/v1/projects',{'title':'Container synthetic acceptance','description':'Generated silence and mock results only'},expected=201)
    pid=project['id'];jobs=f'/api/v1/projects/{pid}/jobs'
    output=io.BytesIO()
    with wave.open(output,'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000);audio.writeframes(b'\0\0'*(16000*36))
    body=output.getvalue();digest=hashlib.sha256(body).hexdigest()
    job=request('POST',jobs,{'request_id':str(uuid4()),'file_name':'container-synthetic.wav','size_bytes':len(body),'sha256':digest,'consent':'authorized_non_student'},expected=201)
    path=jobs+'/'+job['id']
    request('PUT',path+'/audio?offset=0',body)
    request('POST',path+'/complete',expected=202)
    assert wait(path,{'READY','FAILED'})['status']=='READY'
    run=request('POST',path+'/runs',{'request_id':str(uuid4()),'scenario':'disagreement'},expected=202)
    base=path+'/runs/'+run['id']
    assert wait(base,{'SUCCEEDED','PARTIAL','FAILED'})['status']=='SUCCEEDED'
    original=request('GET',base+'/transcript');part=original['segments'][0]
    changed=request('PATCH',base+'/transcript/segments/'+part['id'],{'request_id':str(uuid4()),'revision':part['revision'],
        'text':'=Container synthetic revision','speaker':'Synthetic researcher','status':'REVIEWED'})
    assert changed['revision']==2 and changed['original_text']==part['text']
    comparison=request('POST',base+'/comparison',{'glossary':['질량']})
    assert len(comparison['successful_providers'])==3
    preview=request('POST',base+'/validation/preview',{})
    assert preview['result']['vad_reason']=='MOCK_TEXT_NOT_FROM_AUDIO'
    pipeline=request('POST',base+'/validation/reports',{'request_id':str(uuid4()),'source_fingerprint':preview['result']['source_fingerprint'],
        'expected_result_sha256':preview['result_sha256'],'label':'Container synthetic validation'},expected=201)
    context=request('POST',base+'/validation/preview',{'parent_report_id':pipeline['id'],'selected_units':['v1']})
    assert context['result']['units'][0]['stages']['additional']['independent_evidence_added'] is False
    source=request('GET',base+'/evaluation/sources?validation_report_id='+pipeline['id'])
    evaluation={'request_id':str(uuid4()),'source_fingerprint':source['source_fingerprint'],'validation_report_id':pipeline['id'],
        'label':'Container synthetic evaluation','reference_kind':'synthetic_example','reference_basis':'Independent generated example, not speech truth',
        'reference_checked':True,'reference_independent':False,'consent':'authorized_non_student_reference','units':[{'id':'u1','text':'별도 합성 기준문'}]}
    report=request('POST',base+'/evaluation/reports',evaluation,expected=201)
    url=base+'/evaluation/reports/'+report['id']
    assert request('GET',url+'/validation-evidence')==pipeline
    checked_zip(url,report)
    request('GET','/api/v1/projects/'+pid,token='mock-other',expected=404)
    transcript=request('GET',base+'/transcript')
    assert len(request('GET',base+'/transcript/history')['items'])==1
    for extension in ('txt','csv','json'):
        assert request('GET',base+'/transcript/export?format='+extension)
    assert hashlib.sha256(request('GET',path+'/audio')).hexdigest()==digest
    assert request('GET',base)['external_asr_calls']==0
    # This protocol has no web routes and can only construct fixed public temp assets.
    from app.services.retention_fixture import ADMIN,OWNER,PATHS,PURPOSE,disposable_fixture
    with disposable_fixture() as fixture:
        preserved=fixture.read_artifact(OWNER,'reviewed_transcript')
        fixture.set_policy(ADMIN,0,{key:0 for key in PATHS},'Container public fixture execution only')
        selection=['asr_original'];value=fixture.preview(OWNER,selection)
        plan=fixture.request(OWNER,uuid4(),selection,value['preview_sha256'],'Public fixture only')
        value=fixture.approval_preview(ADMIN,plan['id'])
        plan=fixture.approve(ADMIN,plan['id'],plan['revision'],value['preview_sha256'],PURPOSE)
        assert fixture.execute_one(ADMIN,plan['id'],plan['revision'],uuid4())['state']=='COMPLETED'
        assert fixture.read_artifact(OWNER,'reviewed_transcript')==preserved
        assert fixture.export_review(OWNER,'json')[0]
    assert request('GET',base+'/transcript')==transcript
    print(json.dumps({'retention_fixture_container':'verified_public_temp_only','application_data_unchanged':True}))
    STATE.write_text(json.dumps({'base':base,'audio_sha256':digest,'transcript':transcript,'report':report,'pipeline':pipeline,'evaluation_input':evaluation}),encoding='utf-8')
    print(json.dumps({'container_flow':'upload_mock_compare_edit_save_validation_evaluation_zip_verified','app_version':health['version'],
        'asr_providers':3,'new_external_calls':0,'real_student_data':False}))


def verify():
    ready();saved=json.loads(STATE.read_text(encoding='utf-8'));base=saved['base']
    assert request('GET',base+'/transcript')==saved['transcript']
    report=saved['report'];url=base+'/evaluation/reports/'+report['id']
    assert request('GET',url)==report and request('GET',url+'/validation-evidence')==saved['pipeline']
    assert request('POST',base+'/evaluation/reports',saved['evaluation_input'],expected=201)==report
    checked_zip(url,report)
    assert request('GET',base)['external_asr_calls']==0
    print(json.dumps({'container_restart_persistence':'verified','originals_and_saved_versions_unchanged':True,'external_asr_calls':0}))


if __name__=='__main__':
    if sys.argv[1:] == ['create']: create()
    elif sys.argv[1:] == ['verify']: verify()
    else: raise SystemExit('Pass create or verify inside the disposable acceptance container.')
