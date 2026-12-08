from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.models import StrictModel


class UploadInput(StrictModel):
    request_id: UUID
    file_name: str = Field(min_length=1, max_length=180)
    size_bytes: int = Field(ge=1, strict=True)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    consent: Literal["authorized_non_student"]
    participant_count: int | None = Field(default=None, ge=1, le=100, strict=True)

    @field_validator("file_name")
    @classmethod
    def safe_name(cls, value):
        name = value.replace("\\", "/").rsplit("/", 1)[-1]
        name = "".join(c for c in name if c.isprintable()).strip()
        if not name or name.rsplit(".", 1)[-1].lower() not in {"mp3", "wav"}:
            raise ValueError("MP3 또는 WAV 파일을 선택하세요.")
        return name


class AudioInfo(BaseModel):
    format: str
    codec: str
    duration_seconds: float
    sample_rate: int
    channels: int
    stream_bitrate_bps: int | None = Field(default=None, ge=1, le=1000000000, strict=True)
    container_bitrate_bps: int | None = Field(default=None, ge=1, le=1000000000, strict=True)


class UploadJob(BaseModel):
    id: str
    project_id: str
    owner_uid: str
    file_name: str
    size_bytes: int
    sha256: str
    consent: Literal["authorized_non_student"]
    participant_count: int | None = Field(default=None, ge=1, le=100, strict=True)
    status: Literal["UPLOADING", "VALIDATING", "READY", "FAILED", "CANCELLED", "EXPIRED"]
    uploaded_bytes: int = 0
    archived: bool = False
    revision: int = 1
    created_at: str
    updated_at: str
    expires_at: str
    storage: Literal["server_private_disk", "gcs_private"] = "server_private_disk"
    storage_object: str | None = Field(default=None, max_length=500)
    audio: AudioInfo | None = None
    error: str | None = None
    chunk_bytes: int = 4 * 1024 * 1024
