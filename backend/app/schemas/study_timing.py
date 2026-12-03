from typing import Literal
from uuid import UUID
from pydantic import Field, model_validator
from app.schemas.models import StrictModel

Condition = Literal['cloudflare', 'google', 'openrouter', 'consensus', 'assisted_review']


class TimingStart(StrictModel):
    request_id: UUID
    condition: Condition


class TimingChange(StrictModel):
    request_id: UUID
    expected_revision: int = Field(ge=1, strict=True)
    action: Literal['heartbeat', 'pause', 'resume', 'finish', 'exclude', 'include']
    reason: str = Field(default='', max_length=160)

    @model_validator(mode='after')
    def require_reason(self):
        self.reason = self.reason.strip()
        if self.action in {'exclude', 'include'} and not self.reason:
            raise ValueError('측정 제외·복원의 이유를 입력하세요.')
        return self


class OwnTimingPause(StrictModel):
    request_id: UUID
    expected_revision: int = Field(ge=1, strict=True)
    project_id: UUID
    job_id: UUID
    run_id: UUID
    session_id: UUID
