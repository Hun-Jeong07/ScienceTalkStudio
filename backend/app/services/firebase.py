import logging
import os

import firebase_admin
from firebase_admin import auth, credentials, firestore
from firebase_admin import exceptions as firebase_errors
from fastapi import HTTPException
from google.auth.credentials import AnonymousCredentials
from requests import exceptions as request_errors

from app.config import Settings


logger = logging.getLogger(__name__)


class EmulatorCredential(credentials.Base):
    def get_credential(self):
        return AnonymousCredentials()


def firebase_app(settings: Settings):
    """운영 ADC와 로컬 Emulator를 명시적으로 분리한다."""
    if settings.auth_mode == "emulator":
        os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = settings.firebase_auth_emulator_host
        os.environ["FIRESTORE_EMULATOR_HOST"] = settings.firestore_emulator_host
        credential = EmulatorCredential()
    else:
        if os.getenv("FIREBASE_AUTH_EMULATOR_HOST") or os.getenv("FIRESTORE_EMULATOR_HOST"):
            raise RuntimeError("Firebase 모드에서 Emulator 환경변수를 제거하세요.")
        credential = credentials.ApplicationDefault()
    name = f"sciencetalk-{settings.auth_mode}-{settings.firebase_project_id}"
    try:
        return firebase_admin.get_app(name)
    except ValueError:
        return firebase_admin.initialize_app(credential, {"projectId": settings.firebase_project_id}, name=name)


class FirebaseIdentity:
    def __init__(self, app, mode: str):
        self.app = app
        self.mode = mode

    def verify(self, token: str) -> dict:
        try:
            claims = auth.verify_id_token(token, app=self.app, check_revoked=True)
        except firebase_errors.PermissionDeniedError:
            # Cross-project Firebase Auth can temporarily lack users.get even
            # though offline ID-token verification is fully available. Keep
            # signature, audience, issuer and expiry checks in place instead
            # of making every valid login unavailable. Firebase ID tokens are
            # short-lived, so this fallback only delays revocation detection
            # until the current token expires.
            logger.warning(
                "Firebase revocation lookup was denied; using offline token verification"
            )
            try:
                claims = auth.verify_id_token(
                    token, app=self.app, check_revoked=False
                )
            except (
                auth.CertificateFetchError,
                firebase_errors.PermissionDeniedError,
                firebase_errors.UnavailableError,
                firebase_errors.InternalError,
                request_errors.RequestException,
            ):
                raise HTTPException(503, "인증 서비스에 연결할 수 없습니다.") from None
        except (
            auth.CertificateFetchError,
            firebase_errors.UnavailableError,
            firebase_errors.InternalError,
            request_errors.RequestException,
        ):
            raise HTTPException(503, "인증 서비스에 연결할 수 없습니다.") from None
        if self.mode == "firebase" and (
            claims.get("firebase", {}).get("sign_in_provider") != "google.com"
            or claims.get("email_verified") is not True
        ):
            raise ValueError("Google 로그인이 필요합니다.")
        return claims


def firestore_client(app):
    return firestore.client(app=app)
