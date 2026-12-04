from typing import Annotated
from uuid import UUID
from pydantic import Field, model_validator
from app.api.validation import ComparisonInput


class PipelineInput(ComparisonInput):
    perform_vad: bool = Field(default=True, strict=True)
    vad_mode: int = Field(default=1, ge=0, le=3, strict=True)
    parent_report_id: UUID | None = None
    selected_units: list[Annotated[str, Field(pattern=r'^(v|a|r)[1-9][0-9]{0,4}$')]] = Field(default_factory=list, max_length=25)

    @model_validator(mode='after')
    def selection(self):
        if bool(self.parent_report_id) != bool(self.selected_units):
            raise ValueError('저장 보고서와 재분석할 구간을 함께 선택하세요.')
        if len(set(self.selected_units)) != len(self.selected_units):
            raise ValueError('구간을 중복 선택할 수 없습니다.')
        return self


class PipelineSave(PipelineInput):
    request_id: UUID
    source_fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    expected_result_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    label: str = Field(default='통합 검증', min_length=1, max_length=100)

    @model_validator(mode='after')
    def label_nonblank(self):
        if not self.label.strip(): raise ValueError('보고서 이름을 입력하세요.')
        return self
