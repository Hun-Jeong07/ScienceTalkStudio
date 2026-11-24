from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """환경변수를 읽되 비밀값이나 전체 설정 객체를 로그에 출력하지 않는다."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )
    app_env: Literal["local", "test", "production"] = "local"
    asr_mode: Literal["mock"] = "mock"
    allowed_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    local_data_dir: Path = BACKEND_ROOT / ".local"
    monthly_budget_krw: int = Field(default=500, ge=0)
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
        if self.app_env == "production":
            raise ValueError("운영 인증·저장소 미구현: Mock 서버의 운영 실행을 차단합니다.")
        if "*" in self.allowed_origins:
            raise ValueError("CORS에는 명시적인 로컬 출처를 지정하세요.")
        return self
