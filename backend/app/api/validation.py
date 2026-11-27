from typing import Annotated
from uuid import UUID
from contextlib import contextmanager
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, field_validator

from app.api.projects import approved_user
from app.schemas.models import StrictModel, User
from app.services.validation import analyze_run, evaluate


class ComparisonInput(StrictModel):
    glossary: list[Annotated[str, Field(min_length=1, max_length=60)]] = Field(default_factory=list, max_length=100)

    @field_validator("glossary")
    @classmethod
    def clean(cls, terms):
        import unicodedata
        return list(dict.fromkeys(unicodedata.normalize("NFC", t.strip()) for t in terms if t.strip()))


class EvaluationInput(StrictModel):
    reference: str = Field(max_length=10000)
    hypothesis: str = Field(max_length=10000)


router = APIRouter(tags=["validation"])
_slot = BoundedSemaphore(1)


@contextmanager
def analysis_slot():
    if not _slot.acquire(blocking=False):
        raise HTTPException(429, "다른 비교를 처리 중입니다. 잠시 후 다시 시도하세요.")
    try:
        yield
    finally:
        _slot.release()


@router.post("/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/comparison")
def comparison(project_id: str, job_id: UUID, run_id: UUID, payload: ComparisonInput, request: Request,
               user: User = Depends(approved_user)):
    with analysis_slot():
        return analyze_run(request.app.state.transcription, project_id, str(job_id), str(run_id), user, payload.glossary)


@router.post("/api/v1/evaluation")
def evaluation(payload: EvaluationInput, user: User = Depends(approved_user)):
    with analysis_slot():
        return evaluate(payload.reference, payload.hypothesis)
