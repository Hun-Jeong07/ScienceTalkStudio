from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request

from app.api.projects import approved_user
from app.schemas.models import User
from app.schemas.transcription import ProviderState, TranscriptionRun
from app.services.clova_import import normalized_sentence_records, normalized_transcript, preview_workbook

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/clova-import",
    tags=["clova import"],
)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _context(request, project_id, job_id, run_id, user, write=False):
    service = request.app.state.transcription
    service.jobs.access(project_id, user, write)
    job = service.jobs.repo.get(project_id, job_id)
    run = service.repo.get(project_id, job_id, run_id)
    if job["sha256"] != run["source_sha256"]:
        raise HTTPException(409, "음성과 전사 실행의 원본 참조가 다릅니다.")
    if run["status"] in {"QUEUED", "RUNNING"}:
        raise HTTPException(409, "기존 ASR 실행이 끝난 뒤 클로바노트 결과를 추가하세요.")
    return service, job, run


@router.post("/preview")
def preview(
    project_id: str, job_id: UUID, run_id: UUID, request: Request,
    workbook: Annotated[bytes, Body(media_type=XLSX)],
    user: User = Depends(approved_user),
):
    _, job, _ = _context(request, project_id, str(job_id), str(run_id), user)
    result = preview_workbook(workbook, int(job["audio"]["duration_seconds"] * 1000))
    return {**result, "source_audio_sha256": job["sha256"]}


@router.post("/confirm", response_model=TranscriptionRun)
def confirm(
    project_id: str, job_id: UUID, run_id: UUID, request: Request,
    workbook: Annotated[bytes, Body(media_type=XLSX)],
    sheet: Annotated[str, Query(min_length=1, max_length=100)],
    workbook_sha256: Annotated[str, Header(alias="X-ScienceTalk-Workbook-SHA256", pattern=r"^[0-9a-f]{64}$")],
    source_audio_sha256: Annotated[str, Header(alias="X-ScienceTalk-Source-SHA256", pattern=r"^[0-9a-f]{64}$")],
    same_recording: Annotated[str, Header(alias="X-ScienceTalk-Same-Recording")],
    user: User = Depends(approved_user),
):
    service, job, run = _context(request, project_id, str(job_id), str(run_id), user, write=True)
    if same_recording != "confirmed" or source_audio_sha256 != job["sha256"]:
        raise HTTPException(409, "같은 원본 녹음인지 확인한 뒤 다시 가져오세요.")
    digest, parsed, transcript = normalized_transcript(
        workbook, sheet, int(job["audio"]["duration_seconds"] * 1000), run["mode"]
    )
    if digest != workbook_sha256:
        raise HTTPException(409, "미리보기한 엑셀 파일과 선택한 파일이 다릅니다.")
    envelope = {
        "mode": run["mode"], "audio_processed": False, "source_sha256": run["source_sha256"],
        "raw": {
            "kind": "clova_note_xlsx", "workbook_sha256": digest, "sheet": parsed.name,
            "utterance_count": len(parsed.rows), "same_recording_confirmed": True,
            "sentence_records": normalized_sentence_records(parsed),
            "sentence_layer": {
                "algorithm": "clova-sentence-axis-v1",
                "limitations": ["SPLIT_IS_NOT_TIMING_CONFIRMATION", "CLOVA_END_TIMES_UNKNOWN", "HUMAN_REVIEW_REQUIRED"],
            },
        },
        "transcript": transcript.model_dump(),
    }
    service.write_artifact(run, "clova-source.xlsx", workbook)
    result_digest = service.write_result(run, "clova", envelope)
    for _ in range(5):
        current = service.repo.get(project_id, str(job_id), str(run_id))
        old = current.get("providers", {}).get("clova")
        if old and old.get("status") == "SUCCEEDED":
            if old.get("result_sha256") != result_digest:
                raise HTTPException(409, "이미 다른 클로바노트 원본을 가져왔습니다.")
            return service.snapshot(current)
        state = ProviderState(
            status="SUCCEEDED", result_run_id=str(run_id), result_sha256=result_digest,
            attempts=1, completed_chunks=1, total_chunks=1,
        ).model_dump()
        providers = {**current["providers"], "clova": state}
        statuses = [item["status"] for item in providers.values()]
        status = "SUCCEEDED" if all(value == "SUCCEEDED" for value in statuses) else "PARTIAL"
        try:
            return service.snapshot(service.repo.update(current, providers=providers, status=status))
        except HTTPException as error:
            if error.status_code != 409:
                raise
    raise HTTPException(409, "전사 실행이 변경되었습니다. 새로고침한 뒤 다시 시도하세요.")
