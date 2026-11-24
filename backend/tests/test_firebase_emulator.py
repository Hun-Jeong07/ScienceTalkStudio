import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from firebase_admin import auth

from app.config import Settings
from app.main import create_app
from app.services.firebase import firebase_app

pytestmark=pytest.mark.skipif(os.getenv("RUN_FIREBASE_EMULATOR_TESTS")!="1", reason="Firebase Emulator 통합 테스트 전용")


def test_auth_approval_firestore_projects_and_isolation(tmp_path):
    settings=Settings(_env_file=None,app_env="test",auth_mode="emulator",firebase_project_id="demo-sciencetalk",firebase_auth_emulator_host="127.0.0.1:9099",firestore_emulator_host="127.0.0.1:8080",local_data_dir=tmp_path)
    sdk=firebase_app(settings)
    def identity(label):
        email=f"{label}-{uuid4().hex}@example.invalid"
        user=auth.create_user(email=email,email_verified=True,password="local-test-password-123",display_name=label,app=sdk)
        response=httpx.post("http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=emulator-only",json={"email":email,"password":"local-test-password-123","returnSecureToken":True})
        response.raise_for_status()
        return user.uid,email,{"Authorization":"Bearer "+response.json()["idToken"]}
    admin_uid,_,admin=identity("admin");uid,email,researcher=identity("researcher");_,_,outsider=identity("outsider")
    settings.bootstrap_admin_uids=[admin_uid]
    client=TestClient(create_app(settings))
    assert client.get("/api/v1/me",headers=admin).json()["role"] == "admin"
    assert client.get("/api/v1/me",headers=researcher).json()["role"] == "pending"
    assert client.post("/api/v1/jobs",headers=researcher).status_code == 403
    assert client.patch(f"/api/v1/admin/users/{uid}",json={"role":"researcher"},headers=admin).status_code == 200
    p=client.post("/api/v1/projects",json={"title":"Emulator 연구","description":"합성 테스트"},headers=researcher)
    assert p.status_code == 201
    pid=p.json()["id"]
    # 새 앱 인스턴스에서도 같은 Firestore 데이터를 읽는다.
    restarted=TestClient(create_app(settings))
    assert restarted.get(f"/api/v1/projects/{pid}",headers=researcher).json()["title"] == "Emulator 연구"
    outsider_uid=client.get("/api/v1/me",headers=outsider).json()["uid"]
    client.patch(f"/api/v1/admin/users/{outsider_uid}",json={"role":"collaborator"},headers=admin)
    assert client.get(f"/api/v1/projects/{pid}",headers=outsider).status_code == 404
    project=client.patch(f"/api/v1/projects/{pid}",json={"title":"수정","revision":1},headers=researcher)
    assert project.status_code == 200 and project.json()["revision"] == 2
    assert client.patch(f"/api/v1/projects/{pid}",json={"title":"충돌","revision":1},headers=researcher).status_code == 409
    outsider_profile=client.get("/api/v1/me",headers=outsider).json()
    shared=client.post(f"/api/v1/projects/{pid}/collaborators",json={"email":outsider_profile["email"],"revision":2},headers=researcher)
    assert shared.status_code == 200
    assert client.get(f"/api/v1/projects/{pid}",headers=outsider).status_code == 200
    assert client.get("/api/v1/me",headers={"Authorization":"Bearer mock-admin"}).status_code == 401
    assert client.patch(f"/api/v1/admin/users/{uid}",json={"role":"pending"},headers=admin).status_code == 200
    assert client.get(f"/api/v1/projects/{pid}",headers=researcher).status_code == 403
