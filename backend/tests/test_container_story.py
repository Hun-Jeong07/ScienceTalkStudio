"""Validate the reusable HTTP acceptance story before the Docker-only CI layer."""
import importlib.util
import io
from pathlib import Path
from urllib.error import HTTPError
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app


def test_exported_validation_error_contract_matches_actual_private_response(tmp_path):
    client=TestClient(create_app(Settings(_env_file=None,app_env='test',auth_mode='mock',local_data_dir=tmp_path)))
    schema=client.get('/openapi.json').json()
    response=client.post('/api/v1/projects',headers={'Authorization':'Bearer mock-researcher'},json={'title':None})
    assert response.status_code==422 and isinstance(response.json()['detail'],list)
    assert set(response.json())=={'detail'}
    assert all(set(issue)=={'loc','msg','type'} for issue in response.json()['detail'])
    model=schema['paths']['/api/v1/projects']['post']['responses']['422']['content']['application/json']['schema']['$ref'].rsplit('/',1)[-1]
    variants=schema['components']['schemas'][model]['properties']['detail']['anyOf']
    assert {variant['type'] for variant in variants}=={'string','array'}


def test_container_http_story_and_restart_using_only_synthetic_data(tmp_path,monkeypatch):
    source=Path(__file__).resolve().parents[2]/'scripts'/'container-smoke.py'
    spec=importlib.util.spec_from_file_location('container_smoke_story',source)
    smoke=importlib.util.module_from_spec(spec);spec.loader.exec_module(smoke)
    smoke.STATE=tmp_path/'acceptance.json'
    settings=Settings(_env_file=None,app_env='test',auth_mode='mock',asr_mode='mock',local_data_dir=tmp_path)
    clients=[]
    class Response:
        def __init__(self,value):self.value=value;self.status=value.status_code;self.headers=value.headers
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self):return self.value.content
    def open_request(request,timeout):
        assert request.full_url.startswith('http://127.0.0.1:8080/')
        value=clients[-1].request(request.get_method(),request.full_url,headers=dict(request.header_items()),content=request.data)
        if value.status_code>=400:raise HTTPError(request.full_url,value.status_code,'synthetic',value.headers,io.BytesIO(value.content))
        return Response(value)
    monkeypatch.setattr(smoke,'urlopen',open_request)
    with TestClient(create_app(settings)) as client:
        clients.append(client);smoke.create()
    with TestClient(create_app(settings)) as client:
        clients.append(client);smoke.verify()
