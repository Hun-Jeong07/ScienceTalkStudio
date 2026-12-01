import hashlib
import json
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from test_uploads import OWNER, OTHER, ADMIN, setup, create, put, process, wav_bytes
from test_review import completed


@pytest.mark.parametrize('count', [None, 1, 4, 100])
def test_participant_count_is_reported_not_inferred_and_survives_restart(setup, count):
    client, app, path, settings = setup
    audio=wav_bytes()
    response,body=create(client,path,audio,participant_count=count)
    assert response.status_code==201 and response.json()['participant_count']==count
    job=response.json(); assert put(client,path,job,audio).status_code==200
    client.post(f"{path}/{job['id']}/complete",headers=OWNER); process(app)
    restarted=TestClient(create_app(settings)); saved=restarted.get(f"{path}/{job['id']}",headers=OWNER).json()
    assert saved['participant_count']==count
    assert saved['audio']['stream_bitrate_bps']==256000 and saved['audio']['container_bitrate_bps']>256000
    assert restarted.post(path,headers=OWNER,json=body).json()['id']==job['id']
    assert restarted.post(path,headers=OWNER,json={**body,'participant_count':2 if count!=2 else 3}).status_code==409
    assert restarted.get(f"{path}/{job['id']}/audio",headers=OWNER).content==audio
    for outsider in (OTHER,ADMIN): assert restarted.get(f"{path}/{job['id']}",headers=outsider).status_code==404


@pytest.mark.parametrize('value', [0,-1,101,1.5,True,'4'])
def test_invalid_participant_counts_do_not_create_uploads(setup,value):
    client, app, path, _=setup
    assert create(client,path,wav_bytes(),participant_count=value)[0].status_code==422
    assert app.state.jobs.repo.list(path.split('/')[4])==[]


@pytest.mark.parametrize('stream,container,expected', [
    ('192000','192012',(192000,192012)),('N/A',None,(None,None)),('0','-1',(None,None)),
    (True,'1.2',(None,None)),('999999999999999999','１２３',(None,None)),
])
def test_optional_bitrate_fields_are_not_guessed_or_confused(setup,monkeypatch,stream,container,expected):
    _,app,_,_=setup
    data={'streams':[{'codec_type':'audio','codec_name':'mp3','sample_rate':'44100','channels':2,'bit_rate':stream}],
          'format':{'format_name':'mp3','duration':'2','bit_rate':container}}
    monkeypatch.setattr('app.services.audio_storage.subprocess.run',lambda *a,**k:SimpleNamespace(stdout=json.dumps(data).encode()))
    result=app.state.jobs.storage.probe(app.state.jobs.storage.root/'unused.audio',{'file_name':'synthetic.mp3'})
    assert (result['stream_bitrate_bps'],result['container_bitrate_bps'])==expected


def test_legacy_jobs_remain_readable_without_persisting_fake_metadata(setup):
    client,app,path,_=setup
    job=create(client,path,wav_bytes())[0].json()
    with app.state.repo.lock:
        data=app.state.repo.read(); data['jobs'][job['project_id']][job['id']].pop('participant_count',None);app.state.repo.write(data)
    before=app.state.jobs.repo.get(job['project_id'],job['id'])
    saved=client.get(f"{path}/{job['id']}",headers=OWNER).json()
    assert saved['participant_count'] is None
    assert app.state.jobs.repo.get(job['project_id'],job['id'])==before


def test_editor_export_carries_metadata_without_review_or_original_writes(setup,monkeypatch):
    client,app,path,_,job,run=completed(setup,monkeypatch)
    with app.state.repo.lock:
        data=app.state.repo.read();data['jobs'][job['project_id']][job['id']]['participant_count']=4;app.state.repo.write(data)
    source=app.state.transcription.folder(job['id'],run['id'])/'cloudflare.json'
    before=hashlib.sha256(source.read_bytes()).digest(); records=app.state.review.repo.snapshot(run)
    transcript=client.get(path,headers=OWNER).json()
    assert transcript['audio']['participant_count']==4 and transcript['audio']['stream_bitrate_bps']==256000
    exported=client.get(path+'/export?format=json',headers=OWNER).json()
    assert exported['audio']==transcript['audio']
    assert hashlib.sha256(source.read_bytes()).digest()==before and app.state.review.repo.snapshot(run)==records
