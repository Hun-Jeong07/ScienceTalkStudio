from uuid import UUID
from pydantic import Field, field_validator
from app.schemas.models import StrictModel


class UsagePolicy(StrictModel):
    monthly_budget_krw: int = Field(default=500, ge=0, le=500, strict=True)
    cloudflare_paused: bool = Field(default=False, strict=True)
    daily_calls: int = Field(default=240, ge=1, le=240, strict=True)
    daily_seconds: int = Field(default=7200, ge=1, le=7200, strict=True)
    monthly_calls: int = Field(default=7440, ge=1, le=7440, strict=True)
    monthly_seconds: int = Field(default=223200, ge=1, le=223200, strict=True)
    user_daily_calls: int = Field(default=240, ge=1, le=240, strict=True)
    user_daily_seconds: int = Field(default=7200, ge=1, le=7200, strict=True)
    api_per_minute: int = Field(default=300, ge=30, le=600, strict=True)
    analysis_per_minute: int = Field(default=60, ge=1, le=60, strict=True)
    create_per_minute: int = Field(default=30, ge=1, le=60, strict=True)


class PolicyUpdate(StrictModel):
    request_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    policy: UsagePolicy
    reason: str = Field(min_length=1, max_length=300)

    @field_validator('reason')
    @classmethod
    def not_blank(cls, value):
        if not value.strip(): raise ValueError('변경 이유를 입력하세요.')
        return value.strip()
