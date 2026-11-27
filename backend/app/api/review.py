from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import Field, model_validator

from app.api.projects import approved_user
from app.schemas.models import SegmentEdit, StrictModel, User
from app.services.export import export_transcript


class TimingEdit(StrictModel):
    start_ms: int | None = Field(ge=0, strict=True)
    end_ms: int | None = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def ordered(self):
        if (self.start_ms is None) != (self.end_ms is None) or (self.start_ms is not None and self.end_ms <= self.start_ms):
            raise ValueError("시작·종료 시각을 함께 입력하고 시작보다 종료를 크게 지정하세요.")
        return self


class ReviewEdit(SegmentEdit):
    request_id: UUID
    timing: TimingEdit | None = None


router = APIRouter(prefix="/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/transcript", tags=["review"])


@router.get("")
def detail(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.get(project_id, str(job_id), str(run_id), user)


@router.patch("/segments/{segment_id}")
def save(project_id: str, job_id: UUID, run_id: UUID, segment_id: str, payload: ReviewEdit, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.save(project_id, str(job_id), str(run_id), segment_id, payload, user)


@router.get("/history")
def history(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user),
            offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=20, ge=1, le=100)):
    return request.app.state.review.history(project_id, str(job_id), str(run_id), user, offset, limit)


@router.get("/export")
def export(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user),
           format: Literal["txt", "csv", "json"] = "txt"):
    transcript = request.app.state.review.export(project_id, str(job_id), str(run_id), user)
    if format == "json":
        history = request.app.state.review.history(project_id, str(job_id), str(run_id), user, limit=100)
        revisions = {s["id"]: s["revision"] for s in transcript["segments"]}
        events = [e for e in history["items"] if e["after"]["revision"] <= revisions.get(e["segment_id"], 0)]
        transcript.update(edits=events, history_truncated=history["next_offset"] is not None or len(events) != len(history["items"]))
    content, mime = export_transcript(transcript, format)
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="sciencetalk-{run_id}.{format}"'})
