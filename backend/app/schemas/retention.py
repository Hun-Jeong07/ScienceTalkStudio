from typing import Literal
from uuid import UUID
from pydantic import Field, field_validator, model_validator
from app.schemas.models import StrictModel

Category = Literal['original_audio', 'temporary_audio', 'asr_original', 'reviewed_transcript', 'edit_history']
CATEGORIES = ('original_audio', 'temporary_audio', 'asr_original', 'reviewed_transcript', 'edit_history')


class RetentionDays(StrictModel):
    original_audio: int | None = Field(default=None, ge=0, le=36500, strict=True)
    temporary_audio: int | None = Field(default=None, ge=0, le=36500, strict=True)
    asr_original: int | None = Field(default=None, ge=0, le=36500, strict=True)
    reviewed_transcript: int | None = Field(default=None, ge=0, le=36500, strict=True)
    edit_history: int | None = Field(default=None, ge=0, le=36500, strict=True)


class RetentionPolicy(StrictModel):
    days: RetentionDays = Field(default_factory=RetentionDays)
    authority: str = Field(default='', max_length=300)
    automatic_execution: Literal[False] = False

    @field_validator('automatic_execution', mode='before')
    @classmethod
    def no_execution(cls, value):
        if value is not False: raise ValueError('자동 삭제 실행은 연결되지 않았습니다.')
        return value

    @model_validator(mode='after')
    def basis(self):
        self.authority = self.authority.strip()
        if any(v is not None for v in self.days.model_dump().values()) and not self.authority:
            raise ValueError('기간을 정한 연구윤리·동의·기관 지침의 근거를 입력하세요.')
        return self


class AuditInput(StrictModel):
    request_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    reason: str = Field(min_length=1, max_length=300)

    @field_validator('reason')
    @classmethod
    def reason_text(cls, value):
        if not value.strip(): raise ValueError('이유를 입력하세요.')
        return value.strip()


class PolicyInput(AuditInput):
    policy: RetentionPolicy


class HoldInput(AuditInput):
    active: bool = Field(strict=True)


class Selection(StrictModel):
    categories: list[Category] = Field(min_length=1, max_length=5)

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.categories)) != len(self.categories): raise ValueError('자료 종류를 중복 선택할 수 없습니다.')
        self.categories = sorted(self.categories)
        return self


class DeletionInput(Selection):
    request_id: UUID
    preview_token: str = Field(min_length=20, max_length=4096)
    reason: Literal['research_complete', 'mistaken_upload', 'consent_withdrawn', 'other']
    reference: str = Field(default='', max_length=200)


class DecisionInput(AuditInput):
    action: Literal['approve', 'reject', 'withdraw']
    preview_token: str | None = Field(default=None, max_length=4096)
