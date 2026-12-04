from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from pydantic import Field, field_validator, model_validator
from app.schemas.models import StrictModel
from app.schemas.study_timing import Condition

UnitId=Annotated[str,Field(min_length=1,max_length=50,pattern=r'^[A-Za-z0-9_-]+$')]
Judgment=Literal['unscored','correct','error']


class ReferenceUnit(StrictModel):
    id:UnitId
    text:str=Field(min_length=1,max_length=2000)
    speaker:str=Field(default='',max_length=50)
    negation_check:bool=Field(default=False,strict=True)
    terms:list[Annotated[str,Field(min_length=1,max_length=60)]]=Field(default_factory=list,max_length=10)
    overlap:bool=Field(default=False,strict=True)

    @field_validator('text')
    @classmethod
    def nonblank(cls,value):
        if not value.strip(): raise ValueError('기준 발화를 입력하세요.')
        return value

    @field_validator('terms')
    @classmethod
    def terms_nonblank(cls,values):
        if any(not value.strip() for value in values): raise ValueError('빈 용어 검사항목은 사용할 수 없습니다.')
        return values


class UnitJudgment(StrictModel):
    presence:Literal['unscored','present','missing']='unscored'
    negation:Judgment='unscored'
    terms:list[Judgment]=Field(default_factory=list,max_length=10)
    speaker:Judgment='unscored'
    overlap:Judgment='unscored'
    reviewed:Literal['unscored','yes','no']='unscored'


class TimingRef(StrictModel):
    id:UUID
    revision:int=Field(ge=1,strict=True)


class ConditionAssessment(StrictModel):
    scores:dict[UnitId,UnitJudgment]=Field(default_factory=dict,max_length=50)
    timing_sessions:list[TimingRef]=Field(default_factory=list,max_length=20)
    preprocessing_start:datetime|None=None
    preprocessing_end:datetime|None=None
    time_basis:str=Field(default='',max_length=160)

    @model_validator(mode='after')
    def interval(self):
        start,end=self.preprocessing_start,self.preprocessing_end
        if (start is None)!=(end is None): raise ValueError('전체 전처리 시작과 끝을 함께 입력하세요.')
        if start is not None:
            if start.tzinfo is None or end.tzinfo is None or not 0<(end-start).total_seconds()<=7*86400:
                raise ValueError('시간대가 있는 7일 이내의 올바른 전처리 구간을 입력하세요.')
            if not self.time_basis.strip(): raise ValueError('전체 전처리 시각의 측정 근거를 입력하세요.')
        if len({str(row.id) for row in self.timing_sessions})!=len(self.timing_sessions):
            raise ValueError('측정 기록을 중복 선택할 수 없습니다.')
        return self


class ResearchEvaluationInput(StrictModel):
    request_id:UUID
    validation_report_id:UUID|None=None
    source_fingerprint:str=Field(pattern=r'^[a-f0-9]{64}$')
    label:str=Field(min_length=1,max_length=100)
    reference_basis:str=Field(min_length=1,max_length=300)
    reference_kind:Literal['researcher_supplied','synthetic_example']
    reference_checked:Literal[True]
    reference_independent:bool=Field(default=False,strict=True)
    consent:Literal['authorized_non_student_reference']
    units:list[ReferenceUnit]=Field(min_length=1,max_length=50)
    assessments:dict[Condition,ConditionAssessment]=Field(default_factory=dict,max_length=5)

    @model_validator(mode='after')
    def reference(self):
        if self.reference_kind=='researcher_supplied' and not self.reference_independent:
            raise ValueError('연구용 기준문은 제공자 결과와 독립적으로 확인해야 합니다.')
        if not self.label.strip() or not self.reference_basis.strip(): raise ValueError('평가 이름과 기준문 근거를 입력하세요.')
        if len({unit.id for unit in self.units})!=len(self.units): raise ValueError('기준 발화 ID를 중복 사용할 수 없습니다.')
        if sum(len(unit.text) for unit in self.units)>10000: raise ValueError('기준문은 합계 10,000자 이내로 나누세요.')
        return self
