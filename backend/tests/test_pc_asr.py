import json
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
import wave

from fastapi.testclient import TestClient
import pytest

from app.pc_asr import LocalJobs, create_local_app, no_network, read, save, worker


@pytest.fixture
def local(tmp_path):
    model=tmp_path/'model';model.mkdir()
    for name in ('model.bin','config.json','tokenizer.json','vocabulary.txt'):(model/name).write_bytes(b'public fixture')
    jobs=LocalJobs(tmp_path/'jobs',model,launch=False)
    source=tmp_path/'public.wav'
    with wave.open(str(source),'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000);audio.writeframes(b'\0\0'*3200)
    web=tmp_path/'web';(web/'assets').mkdir(parents=True)
    (web/'index.html').write_text('<html><head></head><body>Public PC fixture</body></html>')
    client=TestClient(create_local_app(jobs,web,token='test-local-token'))
    return jobs,source,client,{'X-Local-Token':'test-local-token'}


def test_offline_guard_blocks_connections_and_restores_socket():
    original=socket.socket
    with no_network():
        with pytest.raises(RuntimeError,match='NETWORK_DISABLED'):socket.create_connection(('example.com',443))
        with socket.socket() as connection:
            with pytest.raises(RuntimeError,match='NETWORK_DISABLED'):connection.connect(('127.0.0.1',1))
    assert socket.socket is original


def test_pc_boundary_requires_local_token_and_blocks_external_origins(local):
    _,_,client,headers=local
    assert client.get('/api/local/jobs').status_code==401
    assert client.get('/api/local/jobs',headers={**headers,'Origin':'https://example.com'}).status_code==403
    assert client.get('/api/local/jobs',headers={**headers,'Host':'example.com'}).status_code==400
    response=client.get('/')
    assert 'test-local-token' in response.text
    assert "connect-src 'self'" in response.headers['content-security-policy']
    assert 'Access-Control-Allow-Origin' not in response.headers
    assert client.get('/api/local/jobs',headers=headers).json()['external_calls']==0


def test_actual_audio_upload_worker_contract_and_review_preserve_original(local,monkeypatch):
    jobs,source,client,headers=local
    response=client.post('/api/local/jobs',content=source.read_bytes(),headers={**headers,'X-File-Name':'public.wav','Content-Type':'application/octet-stream'})
    assert response.status_code==200
    identifier=response.json()['id'];folder=jobs.folder(identifier)
    constructor={}
    class FakeLocalModel:
        def __init__(self,path,**kwargs):constructor.update(path=path,**kwargs)
        def transcribe(self,path,**kwargs):
            assert kwargs['language']=='ko'
            with pytest.raises(RuntimeError,match='NETWORK_DISABLED'):socket.create_connection(('example.com',443))
            return iter([SimpleNamespace(start=0,end=.2,text='공개 합성 발화')]),None
    monkeypatch.setitem(sys.modules,'faster_whisper',SimpleNamespace(WhisperModel=FakeLocalModel))
    worker(folder,jobs.model)
    assert constructor['local_files_only'] is True and constructor['device']=='cpu'
    assert Path(constructor['path'])==jobs.model
    original=(folder/'asr-original.json').read_bytes()
    assert read(folder/'progress.json')['status']=='COMPLETED'
    assert not (folder/'decoded.wav').exists()
    result=client.patch('/api/local/jobs/'+identifier,headers=headers,json={'revision':1,'changes':{'s1':'공개 수정 발화'}})
    assert result.status_code==200 and result.json()['revision']==2
    assert (folder/'asr-original.json').read_bytes()==original
    assert result.json()['edits'][0]['before']=='공개 합성 발화'
    assert client.patch('/api/local/jobs/'+identifier,headers=headers,json={'revision':1,'changes':{'s1':'conflict'}}).status_code==409
    exported=client.get('/api/local/jobs/'+identifier+'/export?format=json',headers=headers).json()
    assert exported['asr_original']['segments'][0]['text']=='공개 합성 발화'
    assert exported['review']['segments'][0]['text']=='공개 수정 발화'
    assert 'source_path' not in json.dumps(exported)
    assert '00:00:00,000 --> 00:00:00,200' in client.get('/api/local/jobs/'+identifier+'/export?format=srt',headers=headers).text


def test_cancellation_keeps_source_and_does_not_load_model(local,monkeypatch):
    jobs,source,_,_=local
    item=jobs.add(source,'public.wav');folder=jobs.folder(item['id'])
    (folder/'cancel.request').write_bytes(b'1')
    original=(folder/'original.wav').read_bytes()
    worker(folder,jobs.model)
    assert read(folder/'progress.json')['status']=='CANCELLED'
    assert (folder/'original.wav').read_bytes()==original
    assert not (folder/'asr-original.json').exists()


def test_invalid_edit_json_is_rejected_without_server_error(local):
    _,_,client,headers=local
    assert client.patch('/api/local/jobs/not-a-job',headers=headers,json=[]).status_code==422


def test_installed_local_decoder_works_offline_with_public_wave(local):
    # Optional runtime check needs no model download and catches the PyAV 19 incompatibility.
    pytest.importorskip('faster_whisper')
    from faster_whisper.audio import decode_audio
    _,source,_,_=local
    with no_network():
        decoded=decode_audio(str(source),sampling_rate=16000)
    assert len(decoded)==3200
