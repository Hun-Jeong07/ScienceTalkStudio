from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.models import StrictModel

Scenario = Literal["success", "disagreement", "partial_failure", "failure", "timeout"]
ProviderKey = Literal["cloudflare", "google", "openrouter"]


class RunInput(StrictModel):
    request_id: UUID
    scenario: Scenario = "disagreement"
    retry_of: UUID | None = None


class ProviderState(BaseModel):
    status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "UNKNOWN", "CANCELLED"] = "PENDING"
    error_code: str | None = None
    result_run_id: str | None = None
    result_sha256: str | None = None
    inherited: bool = False
    attempts: int = 0


class TranscriptionRun(BaseModel):
    id: str
    project_id: str
    job_id: str
    owner_uid: str
    source_sha256: str
    scenario: Scenario
    retry_of: str | None = None
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"] = "QUEUED"
    mode: Literal["mock"] = "mock"
    audio_processed: Literal[False] = False
    external_asr_calls: Literal[0] = 0
    provider_charge_krw: Literal[0] = 0
    providers: dict[ProviderKey, ProviderState]
    cancel_requested: bool = False
    revision: int = 1
    created_at: str
    updated_at: str
    completed_at: str | None = None
    error_code: str | None = None


class AudioSlice(BaseModel):
    index: int = Field(ge=0)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
