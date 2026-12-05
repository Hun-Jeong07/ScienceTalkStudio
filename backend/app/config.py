from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """환경변수를 읽되 비밀값이나 전체 설정 객체를 로그에 출력하지 않는다."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )
    app_env: Literal["local", "test", "production"] = "local"
    asr_mode: Literal["mock", "cloudflare", "multi"] = "mock"
    cloudflare_daily_call_limit: int = Field(default=240, ge=1, le=240)
    cloudflare_daily_audio_seconds: int = Field(default=7200, ge=1, le=7200)
    ffmpeg_path: str = "ffmpeg"
    auth_mode: Literal["mock", "emulator", "firebase"] = "mock"
    firebase_auth_emulator_host: str = ""
    firestore_emulator_host: str = ""
    bootstrap_admin_uids: list[str] = []
    allowed_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    local_data_dir: Path = BACKEND_ROOT / ".local"
    access_audit_enabled: bool = False
    access_audit_key: SecretStr = SecretStr("")
    access_audit_retention_days: int | None = Field(default=None, ge=1, le=3650)
    access_audit_authority: str = Field(default="", max_length=300)
    access_audit_max_records: int = Field(default=100000, ge=100, le=1000000)
    monthly_budget_krw: int = Field(default=500, ge=0)
    upload_max_bytes: int = Field(default=100 * 1024 * 1024, ge=1, le=1024 * 1024 * 1024)
    upload_max_seconds: int = Field(default=7200, ge=1, le=86400)
    upload_disk_limit_bytes: int = Field(default=1024 * 1024 * 1024, ge=1)
    upload_session_seconds: int = Field(default=3600, ge=60, le=86400)
    storage_backend: Literal["local", "gcs"] = "local"
    task_backend: Literal["local", "cloud_tasks"] = "local"
    ffprobe_path: str = "ffprobe"
    firebase_project_id: str = ""
    google_cloud_project: str = ""
    google_cloud_location: str = ""
    gcs_bucket: str = ""
    cloud_tasks_queue: str = ""
    cloud_tasks_location: str = ""
    worker_url: str = ""
    worker_service_account: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token: SecretStr = SecretStr("")
    openrouter_api_key: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def prevent_mock_deployment(self):
        if self.access_audit_enabled:
            import re
            if (not re.fullmatch(r"[0-9a-fA-F]{64}", self.access_audit_key.get_secret_value())
                    or self.access_audit_retention_days is None or not self.access_audit_authority.strip()):
                raise ValueError("접근 기록 활성화에는 서버 전용 32바이트 키·보존 기간·기관 근거가 필요합니다.")
        if self.app_env == "production":
            if self.auth_mode != "firebase" or self.asr_mode != "multi":
                raise ValueError("운영 환경은 Firebase 인증과 세 ASR 모드가 필요합니다.")
            if self.storage_backend != "gcs" or self.task_backend != "cloud_tasks":
                raise ValueError("운영 환경은 GCS 저장소와 Cloud Tasks 작업자가 필요합니다.")
            if not all(value.strip() for value in (
                self.google_cloud_project, self.gcs_bucket, self.cloud_tasks_queue,
                self.cloud_tasks_location, self.worker_url, self.worker_service_account,
            )):
                raise ValueError("운영 GCS·Cloud Tasks 설정을 모두 지정하세요.")
            worker = urlsplit(self.worker_url)
            if worker.scheme != "https" or not worker.hostname or worker.query or worker.fragment:
                raise ValueError("WORKER_URL은 쿼리가 없는 HTTPS Cloud Run 주소여야 합니다.")
        elif self.storage_backend != "local" or self.task_backend != "local":
            raise ValueError("GCS·Cloud Tasks는 명시적인 production 환경에서만 활성화합니다.")
        if self.asr_mode == "cloudflare":
            import re
            if self.auth_mode != "firebase" and self.app_env != "test":
                raise ValueError("실제 Cloudflare 전사는 Firebase 인증 모드에서만 실행합니다.")
            if not re.fullmatch(r"[a-fA-F0-9]{32}", self.cloudflare_account_id) or not self.cloudflare_api_token.get_secret_value().strip():
                raise ValueError("Cloudflare 계정 ID와 서버 토큰을 설정하세요.")
        if self.asr_mode == "multi":
            import re
            if self.auth_mode != "firebase" and self.app_env != "test":
                raise ValueError("실제 세 ASR 전사는 Firebase 인증 모드에서만 실행합니다.")
            if not re.fullmatch(r"[a-fA-F0-9]{32}", self.cloudflare_account_id) or not self.cloudflare_api_token.get_secret_value().strip():
                raise ValueError("Cloudflare 계정 ID와 서버 토큰을 설정하세요.")
            if not self.google_cloud_project.strip() or not self.google_cloud_location.strip():
                raise ValueError("Google Cloud 프로젝트와 위치를 설정하세요.")
            if not self.openrouter_api_key.get_secret_value().strip():
                raise ValueError("OpenRouter 서버 API 키를 설정하세요.")
        if "*" in self.allowed_origins:
            raise ValueError("CORS에는 명시적인 로컬 출처를 지정하세요.")
        if self.auth_mode == "firebase":
            if not self.firebase_project_id or self.firebase_project_id.startswith("demo-"):
                raise ValueError("기존 Firebase 프로젝트 ID를 설정하세요.")
            if self.firebase_auth_emulator_host or self.firestore_emulator_host:
                raise ValueError("Firebase 모드에는 Emulator 설정을 사용할 수 없습니다.")
        if self.auth_mode == "emulator":
            if not self.firebase_project_id.startswith("demo-"):
                raise ValueError("Emulator는 demo- 프로젝트만 사용합니다.")
            for host in (self.firebase_auth_emulator_host, self.firestore_emulator_host):
                parsed = urlsplit("//" + host)
                if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or not parsed.port or parsed.path:
                    raise ValueError("Emulator는 포트가 지정된 루프백 주소만 사용합니다.")
        return self
