from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import Field, field_validator, model_validator

from app.api.projects import approved_user
from app.schemas.models import SegmentEdit, StrictModel, User
from app.services.export import export_transcript
from app.services.review_structure import restructure
from app.services.review_undo import undo, redo
from app.services.audio_coverage import coverage
from app.services.review_insert import insert
from app.services.review_delete import delete
from app.services.review_restore import deleted, restore
from app.services import review_duplicates
from app.services.term_statistics import TermOptions, statistics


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


class StructureInput(StrictModel):
    request_id: UUID
    structure_revision: int = Field(ge=0, strict=True)


class CoverageInput(StrictModel):
    threshold_db: Literal[-45, -35, -25] = -35
    method: Literal['rms', 'webrtc_vad'] = 'rms'
    vad_mode: Literal[0, 1, 2, 3] = 1

    @field_validator('vad_mode', mode='before')
    @classmethod
    def integer_mode(cls, value):
        if type(value) is not int: raise ValueError('VAD 모드는 정수로 입력하세요.')
        return value


class InsertInput(StructureInput):
    segment_revisions: dict[Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")], Annotated[int, Field(ge=1, strict=True)]] = Field(max_length=5000)
    text: str = Field(min_length=1, max_length=5000)
    speaker: str = Field(min_length=1, max_length=30)
    start_ms: int = Field(ge=0, strict=True)
    end_ms: int = Field(gt=0, strict=True)

    @field_validator("text", "speaker")
    @classmethod
    def not_blank(cls, value, info):
        if not value.strip(): raise ValueError("발화와 화자를 입력하세요.")
        return value.strip() if info.field_name == "speaker" else value

    @model_validator(mode="after")
    def ordered(self):
        if self.end_ms <= self.start_ms: raise ValueError("종료 시각은 시작보다 커야 합니다.")
        return self


class DeleteInput(StructureInput):
    segment_id: str = Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")
    revision: int = Field(ge=1, strict=True)


class RestoreInput(DeleteInput):
    deletion_event_id: UUID
    segment_revisions: dict[Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")], Annotated[int, Field(ge=1, strict=True)]] = Field(max_length=5000)


class DuplicateResolveInput(StructureInput):
    result_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    remove_from: Literal["left", "right"]
    left_revision: int = Field(ge=1, strict=True)
    right_revision: int = Field(ge=1, strict=True)


class DuplicateRestoreInput(DeleteInput):
    result_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    exclusion_event_id: UUID
    segment_revisions: dict[Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")], Annotated[int, Field(ge=1, strict=True)]] = Field(max_length=5000)


class RestoreTarget(StrictModel):
    segment_id: str = Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")
    revision: int = Field(ge=1, strict=True)
    deletion_event_id: UUID


class BatchRestoreInput(StructureInput):
    segment_revisions: dict[Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")], Annotated[int, Field(ge=1, strict=True)]] = Field(max_length=5000)
    items: list[RestoreTarget] = Field(min_length=1, max_length=25)

    @model_validator(mode="after")
    def unique_targets(self):
        if len({item.segment_id for item in self.items}) != len(self.items):
            raise ValueError("같은 발화를 중복 선택할 수 없습니다.")
        return self


class SplitInput(DeleteInput):
    text_offset: int = Field(gt=0, strict=True)
    split_ms: int | None = Field(default=None, ge=0, strict=True)


class SpeakerRenameInput(StrictModel):
    request_id: UUID
    speaker_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9:_-]+$")
    from_speaker: str = Field(min_length=1, max_length=30)
    to_speaker: str = Field(min_length=1, max_length=30)
    segment_revisions: dict[
        Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")],
        Annotated[int, Field(ge=1, strict=True)],
    ] = Field(min_length=1, max_length=200)

    @field_validator("from_speaker", "to_speaker")
    @classmethod
    def speaker_not_blank(cls, value):
        if not value.strip():
            raise ValueError("화자 이름을 입력하세요.")
        return value.strip()


class SpeakerIdentityPreviewInput(StrictModel):
    operation: Literal["MERGE", "SPLIT"]
    source_speaker_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9:_-]+$")
    target_speaker_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9:_-]+$")
    segment_ids: list[str] = Field(default_factory=list, max_length=5000)

    @model_validator(mode="after")
    def split_requires_targets(self):
        if self.operation == "SPLIT" and not self.segment_ids:
            raise ValueError("화자 분리는 대상 발화를 하나 이상 선택하세요.")
        if self.source_speaker_id == self.target_speaker_id:
            raise ValueError("원본과 새 화자 ID가 같을 수 없습니다.")
        return self


class SpeakerIdentityInput(SpeakerIdentityPreviewInput):
    request_id: UUID
    segment_revisions: dict[
        Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")],
        Annotated[int, Field(ge=1, strict=True)],
    ] = Field(min_length=1, max_length=5000)


class SpeakerIdentityReplayInput(StrictModel):
    request_id: UUID
    target_event_id: UUID
    segment_revisions: dict[
        Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")],
        Annotated[int, Field(ge=1, strict=True)],
    ] = Field(min_length=1, max_length=5000)


class UndoInput(StructureInput):
    target_event_id: UUID


class MergeInput(StructureInput):
    left_id: str = Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")
    right_id: str = Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")
    left_revision: int = Field(ge=1, strict=True)
    right_revision: int = Field(ge=1, strict=True)
    separator: Literal["", " ", "\n"] = " "
    speaker: str = Field(min_length=1, max_length=30)

    @field_validator("speaker")
    @classmethod
    def speaker_not_blank(cls, value):
        if not value.strip():
            raise ValueError("병합 후 화자를 입력하세요.")
        return value.strip()


class ManualClovaMatchInput(StrictModel):
    request_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    links: dict[
        Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")],
        list[Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")]],
    ] = Field(default_factory=dict, max_length=5000)
    unlinked_sentence_ids: list[Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9:_-]+$")]] = Field(default_factory=list, max_length=5000)


router = APIRouter(prefix="/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/transcript", tags=["review"])


@router.post("/term-statistics")
def term_statistics(project_id: str, job_id: UUID, run_id: UUID, payload: TermOptions, request: Request, user: User = Depends(approved_user)):
    return statistics(request.app.state.review, project_id, str(job_id), str(run_id), user, payload)


@router.get("")
def detail(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.get(project_id, str(job_id), str(run_id), user)


@router.get("/clova-matches")
def clova_matches(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.clova_matches(project_id, str(job_id), str(run_id), user)


@router.post("/clova-matches")
def save_clova_matches(project_id: str, job_id: UUID, run_id: UUID, payload: ManualClovaMatchInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.save_clova_matches(project_id, str(job_id), str(run_id), payload, user)


@router.get("/quality")
def quality(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.quality(project_id, str(job_id), str(run_id), user)


@router.patch("/segments/{segment_id}")
def save(project_id: str, job_id: UUID, run_id: UUID, segment_id: str, payload: ReviewEdit, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.save(project_id, str(job_id), str(run_id), segment_id, payload, user)


@router.post("/speakers/rename")
def rename_speaker(project_id: str, job_id: UUID, run_id: UUID, payload: SpeakerRenameInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.rename_speaker(project_id, str(job_id), str(run_id), payload, user)


@router.post("/speakers/identity/preview")
def speaker_identity_preview(project_id: str, job_id: UUID, run_id: UUID, payload: SpeakerIdentityPreviewInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.speaker_identity_preview(project_id, str(job_id), str(run_id), payload, user)


@router.post("/speakers/identity")
def speaker_identity(project_id: str, job_id: UUID, run_id: UUID, payload: SpeakerIdentityInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.change_speaker_identity(project_id, str(job_id), str(run_id), payload, user)


@router.post("/speakers/identity/undo")
def speaker_identity_undo(project_id: str, job_id: UUID, run_id: UUID, payload: SpeakerIdentityReplayInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.replay_speaker_identity(project_id, str(job_id), str(run_id), payload, user, "UNDO")


@router.post("/speakers/identity/redo")
def speaker_identity_redo(project_id: str, job_id: UUID, run_id: UUID, payload: SpeakerIdentityReplayInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.review.replay_speaker_identity(project_id, str(job_id), str(run_id), payload, user, "REDO")


@router.get("/history")
def history(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user),
            offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=20, ge=1, le=100)):
    return request.app.state.review.history(project_id, str(job_id), str(run_id), user, offset, limit)


@router.post("/split")
def split(project_id: str, job_id: UUID, run_id: UUID, payload: SplitInput, request: Request, user: User = Depends(approved_user)):
    return restructure(request.app.state.review, project_id, str(job_id), str(run_id), payload, user, "SPLIT")


@router.post("/merge")
def merge(project_id: str, job_id: UUID, run_id: UUID, payload: MergeInput, request: Request, user: User = Depends(approved_user)):
    return restructure(request.app.state.review, project_id, str(job_id), str(run_id), payload, user, "MERGE")


@router.post("/undo")
def undo_structure(project_id: str, job_id: UUID, run_id: UUID, payload: UndoInput, request: Request, user: User = Depends(approved_user)):
    return undo(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.post("/redo")
def redo_structure(project_id: str, job_id: UUID, run_id: UUID, payload: UndoInput, request: Request, user: User = Depends(approved_user)):
    return redo(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.post("/insert")
def insert_segment(project_id: str, job_id: UUID, run_id: UUID, payload: InsertInput, request: Request, user: User = Depends(approved_user)):
    return insert(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.post("/coverage")
def audio_coverage(project_id: str, job_id: UUID, run_id: UUID, payload: CoverageInput, request: Request, user: User = Depends(approved_user)):
    return coverage(request.app.state.review, project_id, str(job_id), str(run_id), user, payload.threshold_db, method=payload.method, vad_mode=payload.vad_mode)


@router.post("/delete")
def delete_segment(project_id: str, job_id: UUID, run_id: UUID, payload: DeleteInput, request: Request, user: User = Depends(approved_user)):
    return delete(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.get("/deleted")
def deleted_segments(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return deleted(request.app.state.review, project_id, str(job_id), str(run_id), user)


@router.post("/restore")
def restore_segment(project_id: str, job_id: UUID, run_id: UUID, payload: RestoreInput, request: Request, user: User = Depends(approved_user)):
    return restore(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.post("/restore-batch")
def restore_segments(project_id: str, job_id: UUID, run_id: UUID, payload: BatchRestoreInput, request: Request, user: User = Depends(approved_user)):
    return restore(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.get("/duplicates")
def duplicate_candidates(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return review_duplicates.listing(request.app.state.review, project_id, str(job_id), str(run_id), user)


@router.post("/duplicates/resolve")
def resolve_duplicate(project_id: str, job_id: UUID, run_id: UUID, payload: DuplicateResolveInput, request: Request, user: User = Depends(approved_user)):
    return review_duplicates.resolve(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.post("/duplicates/restore")
def restore_duplicate(project_id: str, job_id: UUID, run_id: UUID, payload: DuplicateRestoreInput, request: Request, user: User = Depends(approved_user)):
    return review_duplicates.restore(request.app.state.review, project_id, str(job_id), str(run_id), payload, user)


@router.get("/export")
def export(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user),
           format: Literal["txt", "csv", "json"] = "txt"):
    transcript = request.app.state.review.export(project_id, str(job_id), str(run_id), user)
    if format == "json":
        history = request.app.state.review.history(project_id, str(job_id), str(run_id), user, limit=100)
        revisions = transcript.get("all_segment_revisions", {s["id"]: s["revision"] for s in transcript["segments"]})
        events = [e for e in history["items"] if (e["after_structure_revision"] <= transcript.get("structure_revision", 0)
                  if e.get("operation") else e["after"]["revision"] <= revisions.get(e["segment_id"], 0))]
        transcript.update(edits=events, history_truncated=history["next_offset"] is not None or len(events) != len(history["items"]))
    content, mime = export_transcript(transcript, format)
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="sciencetalk-{run_id}.{format}"'})
