from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from app.repositories.local import LocalRepository


def headers(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(_env_file=None, app_env="test", local_data_dir=tmp_path)))


def test_pending_cannot_start_jobs_or_access_projects(client):
    auth=headers("mock-pending")
    assert client.get("/api/v1/me",headers=auth).json()["role"] == "pending"
    for path in ("/api/v1/projects","/api/v1/transcripts/demo","/api/v1/exports/demo"):
        assert client.get(path,headers=auth).status_code == 403
    assert client.post("/api/v1/jobs",headers=auth).status_code == 403
    assert client.post("/api/v1/jobs",headers=headers("mock-researcher")).status_code == 501


def test_admin_approval_and_revocation(client):
    pending=headers("mock-pending");admin=headers("mock-admin");other=headers("mock-researcher")
    client.get("/api/v1/me",headers=pending)
    assert client.get("/api/v1/admin/users",headers=other).status_code == 403
    assert client.patch("/api/v1/admin/users/local-pending",json={"role":"researcher"},headers=other).status_code == 403
    assert client.patch("/api/v1/admin/users/local-pending",json={"role":"admin"},headers=admin).status_code == 422
    assert client.patch("/api/v1/admin/users/local-pending",json={"role":"researcher"},headers=admin).status_code == 200
    assert client.get("/api/v1/projects",headers=pending).status_code == 200
    assert client.patch("/api/v1/admin/users/local-pending",json={"role":"pending"},headers=admin).status_code == 200
    assert client.get("/api/v1/projects",headers=pending).status_code == 403
    assert client.patch("/api/v1/admin/users/local-admin",json={"role":"pending"},headers=admin).status_code == 403


def test_projects_edit_archive_restore_and_share(client):
    owner=headers("mock-researcher");other=headers("mock-other")
    client.get("/api/v1/me",headers=other)
    p=client.post("/api/v1/projects",json={"title":"원문","description":"메모"},headers=owner).json()
    url=f"/api/v1/projects/{p['id']}"
    assert client.patch(url,json={"title":"침입","revision":1},headers=other).status_code == 404
    p=client.patch(url,json={"title":"수정","description":"보존","revision":1},headers=owner).json()
    assert p["revision"] == 2
    assert client.patch(url,json={"title":"충돌","revision":1},headers=owner).status_code == 409
    p=client.post(url+"/collaborators",json={"email":"local-other@example.invalid","revision":2},headers=owner).json()
    assert client.get(url,headers=other).status_code == 200
    assert client.get("/api/v1/projects",headers=other).json()["total"] == 1
    assert client.patch(url,json={"title":"공유자 수정","revision":3},headers=other).status_code == 404
    p=client.request("DELETE",url+"/collaborators/local-other",json={"revision":3},headers=owner).json()
    assert client.get(url,headers=other).status_code == 404
    p=client.request("DELETE",url,json={"revision":4},headers=owner).json()
    assert p["archived"] is True
    assert client.get("/api/v1/projects",headers=owner).json()["total"] == 0
    assert client.get("/api/v1/projects?archived=true",headers=owner).json()["total"] == 1
    p=client.post(url+"/restore",json={"revision":5},headers=owner).json()
    assert p["archived"] is False


def test_collaborator_role_cannot_create(client):
    pending=headers("mock-pending");admin=headers("mock-admin")
    client.get("/api/v1/me",headers=pending)
    client.patch("/api/v1/admin/users/local-pending",json={"role":"collaborator"},headers=admin)
    assert client.post("/api/v1/projects",json={"title":"생성"},headers=pending).status_code == 403


def test_firebase_claims_do_not_grant_admin(tmp_path):
    verifier=Mock();verifier.verify.return_value={"uid":"verified-user","name":"사용자","email":"user@example.invalid","role":"admin","approved":True}
    settings=Settings(_env_file=None,app_env="test",auth_mode="firebase",firebase_project_id="existing-project",local_data_dir=tmp_path)
    client=TestClient(create_app(settings,repository=LocalRepository(tmp_path),identity=verifier))
    profile=client.get("/api/v1/me",headers=headers("verified-token")).json()
    assert profile["role"] == "pending" and profile["approved"] is False
    assert client.get("/api/v1/projects",headers=headers("verified-token")).status_code == 403
    verifier.verify.side_effect=ValueError("private-token-details")
    response=client.get("/api/v1/me",headers=headers("mock-admin"))
    assert response.status_code == 401 and "private-token-details" not in response.text


@pytest.mark.parametrize("values", [
    {"auth_mode":"firebase"},
    {"auth_mode":"firebase","firebase_project_id":"existing","firebase_auth_emulator_host":"127.0.0.1:9099"},
    {"auth_mode":"emulator","firebase_project_id":"real-project","firebase_auth_emulator_host":"127.0.0.1:9099","firestore_emulator_host":"127.0.0.1:8080"},
    {"auth_mode":"emulator","firebase_project_id":"demo-test","firebase_auth_emulator_host":"evil.example:9099","firestore_emulator_host":"127.0.0.1:8080"},
])
def test_auth_config_fails_closed(values):
    with pytest.raises(ValidationError): Settings(_env_file=None,**values)


def test_firebase_verifies_revocation_and_google_provider(monkeypatch):
    from app.services.firebase import FirebaseIdentity
    from firebase_admin import auth
    verified=Mock(return_value={"uid":"verified", "email_verified":True, "firebase":{"sign_in_provider":"google.com"}})
    monkeypatch.setattr(auth,"verify_id_token",verified)
    sdk=object()
    identity=FirebaseIdentity(sdk,"firebase")
    assert identity.verify("id-token")["uid"] == "verified"
    verified.assert_called_once_with("id-token",app=sdk,check_revoked=True)
    verified.return_value={"uid":"verified","email_verified":True,"firebase":{"sign_in_provider":"password"}}
    with pytest.raises(ValueError): identity.verify("id-token")


def test_auth_network_failure_is_not_login_failure(monkeypatch):
    from app.services.firebase import FirebaseIdentity
    from firebase_admin import auth
    from fastapi import HTTPException
    monkeypatch.setattr(auth,"verify_id_token",Mock(side_effect=auth.CertificateFetchError("unavailable",None)))
    with pytest.raises(HTTPException) as error:
        FirebaseIdentity(object(),"firebase").verify("id-token")
    assert error.value.status_code == 503


def test_auth_permission_failure_falls_back_to_offline_verification(monkeypatch):
    from app.services.firebase import FirebaseIdentity
    from firebase_admin import auth, exceptions as firebase_errors
    verified = {
        "uid": "verified",
        "email_verified": True,
        "firebase": {"sign_in_provider": "google.com"},
    }
    verify = Mock(
        side_effect=[
            firebase_errors.PermissionDeniedError("firebaseauth.users.get denied"),
            verified,
        ]
    )
    monkeypatch.setattr(auth, "verify_id_token", verify)
    sdk = object()
    assert FirebaseIdentity(sdk, "firebase").verify("id-token") == verified
    assert verify.call_args_list == [
        (("id-token",), {"app": sdk, "check_revoked": True}),
        (("id-token",), {"app": sdk, "check_revoked": False}),
    ]


def test_auth_permission_failure_on_fallback_is_service_unavailable(monkeypatch):
    from app.services.firebase import FirebaseIdentity
    from firebase_admin import auth, exceptions as firebase_errors
    from fastapi import HTTPException

    monkeypatch.setattr(
        auth,
        "verify_id_token",
        Mock(side_effect=firebase_errors.PermissionDeniedError("private permission detail")),
    )
    with pytest.raises(HTTPException) as error:
        FirebaseIdentity(object(), "firebase").verify("id-token")
    assert error.value.status_code == 503
    assert "private permission detail" not in str(error.value.detail)
