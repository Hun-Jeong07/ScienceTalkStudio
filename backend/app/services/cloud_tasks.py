"""Cloud Tasks dispatch and OIDC verification for the production worker boundary."""

from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import quote

import google.auth
import httpx
from fastapi import HTTPException
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token


class CloudTaskDispatcher:
    def __init__(self, settings, client=None):
        self.settings = settings
        self.client = client
        self.credentials = None

    @property
    def parent(self):
        return (
            f"projects/{self.settings.google_cloud_project}/locations/"
            f"{self.settings.cloud_tasks_location}/queues/{self.settings.cloud_tasks_queue}"
        )

    def _token(self):
        if self.credentials is None:
            self.credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
                quota_project_id=self.settings.google_cloud_project,
            )
        if not self.credentials.valid:
            self.credentials.refresh(GoogleRequest())
        if not self.credentials.token:
            raise RuntimeError("Cloud Tasks ADC token unavailable")
        return self.credentials.token

    def enqueue(self, kind: str, identifier: str, payload: dict):
        if kind not in {"audio-validation", "transcription"}:
            raise ValueError("unsupported task kind")
        digest = hashlib.sha256(identifier.encode()).hexdigest()[:32]
        task_id = f"{kind}-{digest}"
        target = self.settings.worker_url.rstrip("/") + f"/internal/tasks/{kind}"
        body = {
            "task": {
                "name": f"{self.parent}/tasks/{task_id}",
                "httpRequest": {
                    "httpMethod": "POST",
                    "url": target,
                    "headers": {"Content-Type": "application/json"},
                    "body": base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode(),
                    "oidcToken": {
                        "serviceAccountEmail": self.settings.worker_service_account,
                        "audience": self.settings.worker_url.rstrip("/"),
                    },
                },
                "dispatchDeadline": "1800s",
            }
        }
        url = f"https://cloudtasks.googleapis.com/v2/{quote(self.parent, safe='/')}/tasks"
        client = self.client or httpx.Client(timeout=20, follow_redirects=False)
        close = self.client is None
        try:
            response = client.post(url, headers={"Authorization": f"Bearer {self._token()}"}, json=body)
            if response.status_code == 409:
                return {"name": body["task"]["name"], "duplicate": True}
            response.raise_for_status()
            return {"name": response.json().get("name", body["task"]["name"]), "duplicate": False}
        finally:
            if close:
                client.close()

    def enqueue_audio_validation(self, job):
        return self.enqueue(
            "audio-validation", f"{job['project_id']}:{job['id']}:{job['sha256']}",
            {"project_id": job["project_id"], "job_id": job["id"]},
        )

    def enqueue_transcription(self, run):
        return self.enqueue(
            "transcription", f"{run['project_id']}:{run['job_id']}:{run['id']}",
            {"project_id": run["project_id"], "job_id": run["job_id"], "run_id": run["id"]},
        )


class CloudTaskAuthenticator:
    def __init__(self, settings, verifier=None):
        self.settings = settings
        self.verifier = verifier or id_token.verify_oauth2_token

    def verify(self, authorization: str | None):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Cloud Tasks 인증이 필요합니다.")
        try:
            claims = self.verifier(
                authorization.removeprefix("Bearer ").strip(),
                GoogleRequest(),
                self.settings.worker_url.rstrip("/"),
            )
        except Exception:
            raise HTTPException(401, "Cloud Tasks OIDC 토큰을 확인할 수 없습니다.") from None
        if claims.get("email") != self.settings.worker_service_account or claims.get("email_verified") is not True:
            raise HTTPException(403, "허용된 Cloud Tasks 서비스 계정이 아닙니다.")
        return claims

