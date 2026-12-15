from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.models import StrictModel

Scenario = Literal["success", "disagreement", "partial_failure", "failure", "timeout"]
ProviderKey = Literal["cloudflare", "google", "openrouter", "clova"]


class RunInput(StrictModel):
    request_id: UUID
    scenario: Scenario = "disagreement"
    retry_of: UUID | None = None


class LiveRunInput(StrictModel):
    request_id: UUID
    # Keep the legacy value for old clients, while new runs use the two-provider
    # consent. The worker never dispatches OpenRouter for a new live run.
    consent: Literal[
        "cloudflare_authorized_non_student",
        "two_asr_authorized_non_student",
        "three_asr_authorized_non_student",
    ]
    segmentation_strategy: Literal["fixed30", "webrtc_boundary"] = "fixed30"
    vad_mode: int = Field(default=1, ge=0, le=3, strict=True)
    plan_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def plan_selection(self):
        if self.segmentation_strategy == "webrtc_boundary" and not self.plan_sha256:
            raise ValueError("선택한 VAD 분할 계획의 예상량을 먼저 확인하세요.")
        if self.segmentation_strategy == "fixed30" and (self.vad_mode != 1 or self.plan_sha256 is not None):
            raise ValueError("고정 분할에는 VAD 설정을 지정할 수 없습니다.")
        return self


class ProviderState(BaseModel):
    status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "UNKNOWN", "CANCELLED", "SKIPPED"] = "PENDING"
    error_code: str | None = None
    result_run_id: str | None = None
    result_sha256: str | None = None
    inherited: bool = False
    attempts: int = 0
    completed_chunks: int = 0
    total_chunks: int = 0


class TranscriptionRun(BaseModel):
    id: str
    project_id: str
    job_id: str
    owner_uid: str
    source_sha256: str
    scenario: Scenario | None
    retry_of: str | None = None
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"] = "QUEUED"
    mode: Literal["mock", "live"] = "mock"
    audio_processed: bool = False
    external_asr_calls: int = Field(default=0, ge=0)
    provider_charge_krw: int | None = 0
    consent: str | None = None
    segmentation_plan: dict | None = None
    segmentation_request: dict | None = None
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
