import asyncio
import csv
import io

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from app.providers.mock_asr import MockASRProvider, PROVIDERS, TEXTS
from app.services.export import safe_cell

AUTH = {"Authorization": "Bearer mock-researcher"}
OTHER = {"Authorization": "Bearer mock-other"}


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, app_env="test", local_data_dir=tmp_path)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def test_health_and_no_cache(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["mode"] == "mock"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/api/v1/me", "/api/v1/projects", "/api/v1/system", "/api/v1/transcripts/demo", "/api/v1/exports/demo"])
def test_auth_required(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer forged"}).status_code == 401


def test_owner_authorization_and_persistence(client, settings):
    response = client.post("/api/v1/projects", json={"title": "힘과 운동", "description": "합성 연구 메모"}, headers=AUTH)
    assert response.status_code == 201
    pid = response.json()["id"]
    assert client.get(f"/api/v1/projects/{pid}", headers=OTHER).status_code == 404
    assert client.get("/api/v1/projects", headers=OTHER).json()["total"] == 0
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(f"/api/v1/projects/{pid}", headers=AUTH).json()["title"] == "힘과 운동"


@pytest.mark.parametrize("payload", [{"title":" "}, {"title":"x", "owner_uid":"hacker"}, {"title":"x"*101}])
def test_project_validation(client, payload):
    assert client.post("/api/v1/projects", json=payload, headers=AUTH).status_code == 422


def test_edit_history_conflict_and_original_preservation(client, settings):
    original = client.get("/api/v1/transcripts/demo", headers=AUTH).json()
    segment = original["segments"][1]
    payload = {"revision":1, "text":"어, 무거운 게 먼저야.", "speaker":"화자 2", "status":"REVIEWED"}
    result = client.patch(f"/api/v1/transcripts/demo/segments/{segment['id']}", json=payload, headers=AUTH)
    assert result.status_code == 200
    assert result.json()["revision"] == 2
    assert client.patch(f"/api/v1/transcripts/demo/segments/{segment['id']}", json=payload, headers=AUTH).status_code == 409
    with TestClient(create_app(settings)) as restarted:
        saved = restarted.get("/api/v1/transcripts/demo", headers=AUTH).json()
        assert saved["raw_runs"] == original["raw_runs"]
        assert saved["segments"][1]["original_text"] == segment["original_text"]
        assert saved["segments"][1]["text"] == payload["text"]
        assert saved["segments"][1]["reviewed_by"] == "local-researcher"
        assert len(saved["edits"]) == 1
        assert saved["edits"][0]["before"]["text"] == segment["text"]


def test_export_and_isolation(client):
    transcript = client.get("/api/v1/transcripts/demo", headers=AUTH).json()
    assert all(s["status"] == "NEEDS_REVIEW" for s in transcript["segments"])
    for format in ("txt", "csv", "json"):
        response = client.get(f"/api/v1/exports/demo?format={format}", headers=AUTH)
        assert response.status_code == 200
        assert f"sciencetalk-mock.{format}" in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(client.get("/api/v1/exports/demo?format=csv", headers=AUTH).text.lstrip("\ufeff"))))
    assert len(rows) == 7
    assert rows[1][-1] == "mock"
    assert client.get("/api/v1/exports/demo?format=html", headers=AUTH).status_code == 422


def test_config_fails_closed():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, asr_mode="live")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, allowed_origins=["*"])
    settings = Settings(_env_file=None, cloudflare_api_token="test-private", openrouter_api_key="test-private-2")
    assert "test-private" not in repr(settings)


def test_edit_keeps_whitespace_and_scientific_misconception(client):
    client.get("/api/v1/transcripts/demo", headers=AUTH)
    text = "  어, 힘이 커지면 속력이 무조건 일정해져.  "
    payload = {"revision": 1, "text": text, "speaker": "화자 1", "status": "NEEDS_REVIEW"}
    response = client.patch("/api/v1/transcripts/demo/segments/s1", json=payload, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["text"] == text


def test_system_reveals_no_credentials(client):
    body = client.get("/api/v1/system", headers=AUTH).json()
    assert body["external_calls_enabled"] is False
    assert "token" not in str(body).lower()
    assert "key" not in str(body).lower()


def test_cors_is_restricted(client):
    response = client.options("/api/v1/projects", headers={"Origin":"https://untrusted.example", "Access-Control-Request-Method":"GET"})
    assert "access-control-allow-origin" not in response.headers
    response = client.options("/api/v1/projects", headers={"Origin":"http://127.0.0.1:5173", "Access-Control-Request-Method":"GET"})
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"


@pytest.mark.parametrize("text", ["=HYPERLINK(\"https://example.com\")", "+1+1", "-1", "@SUM(1)", "  =1"])
def test_csv_formula_injection(text):
    assert safe_cell(text).startswith("'")


@pytest.mark.parametrize("scenario", ["agreement", "disagreement", "missing", "negation"])
def test_mock_scenarios(scenario):
    result = asyncio.run(MockASRProvider(PROVIDERS[2]).transcribe(scenario))
    assert result.mode == "mock"
    assert all(s.timestamp_source == "mock" for s in result.segments)
    if scenario == "missing":
        assert len(result.segments) == 5
    elif scenario == "agreement":
        assert [s.text for s in result.segments] == TEXTS
    elif scenario == "negation":
        assert "있으면" in result.segments[3].text


@pytest.mark.parametrize("scenario,error", [("failure",ConnectionError),("timeout",TimeoutError)])
def test_mock_failures(scenario,error):
    with pytest.raises(error):
        asyncio.run(MockASRProvider(PROVIDERS[0]).transcribe(scenario))
