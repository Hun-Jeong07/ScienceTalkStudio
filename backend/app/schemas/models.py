from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class User(BaseModel):
    uid: str
    display_name: str
    email: str = ""
    role: Literal["admin", "researcher", "collaborator", "pending"] = "pending"
    approved: bool = False
    mode: Literal["mock", "emulator", "firebase"] = "mock"


class ProjectInput(StrictModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("프로젝트 제목이 비어 있습니다.")
        return value.strip()


class Project(ProjectInput):
    id: str
    owner_uid: str
    created_at: str
    updated_at: str = ""
    collaborator_uids: list[str] = []
    revision: int = 1
    archived: bool = False


class ProjectUpdate(ProjectInput):
    revision: int = Field(ge=1)


class RevisionInput(StrictModel):
    revision: int = Field(ge=1)


class InviteInput(RevisionInput):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class ApprovalInput(StrictModel):
    role: Literal["researcher", "collaborator", "pending"]


class CanonicalSegment(BaseModel):
    id: str
    start_ms: int | None = None
    end_ms: int | None = None
    text: str
    speaker_id: str | None = None
    speaker_label: str | None = None
    confidence: float | None = None
    timestamp_source: Literal["provider", "chunk", "forced_alignment", "unknown", "mock"]


class CanonicalTranscript(BaseModel):
    provider: str
    model: str
    language: str = "ko"
    mode: Literal["mock"] = "mock"
    segments: list[CanonicalSegment]


class SegmentEdit(StrictModel):
    revision: int = Field(ge=1)
    text: str = Field(max_length=5000)
    speaker: str = Field(min_length=1, max_length=30)
    status: Literal["NEEDS_REVIEW", "REVIEWED", "UNRESOLVED"]

    @field_validator("speaker")
    @classmethod
    def speaker_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("화자를 입력하세요.")
        return value.strip()
