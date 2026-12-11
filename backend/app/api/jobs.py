import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from google.api_core.exceptions import GoogleAPICallError
from starlette.concurrency import run_in_threadpool
from pydantic import Field

from app.api.projects import approved_user
from app.schemas.jobs import UploadInput, UploadJob
from app.schemas.models import RevisionInput, StrictModel, User
from app.services.audio_storage import (
    OriginalAudioStreamFailure,
    log_original_audio_failure,
)
from app.services.waveform import waveform

router = APIRouter(prefix="/api/v1/projects/{project_id}/jobs", tags=["audio jobs"])


class SpeechInput(StrictModel):
    vad_mode: int = Field(default=1, ge=0, le=3, strict=True)


class UploadSessionInput(StrictModel):
    origin: str = Field(min_length=8, max_length=300)


@router.post('/{job_id}/speech-analysis')
def speech_analysis(project_id: str, job_id: UUID, payload: SpeechInput, request: Request, user: User = Depends(approved_user)):
    from app.services.speech_activity import analyze_speech, public_report
    service=request.app.state.jobs
    job=service.get(project_id,str(job_id),user)
    data=analyze_speech(service,job,payload.vad_mode)
    return {'project_id':project_id, 'job_id':str(job_id), **public_report(data,int(job['audio']['duration_seconds']*1000))}


@router.get("/limits")
def limits(project_id: str, request: Request, user: User = Depends(approved_user)):
    service = request.app.state.jobs
    service.access(project_id, user)
    return {"max_bytes": service.settings.upload_max_bytes, "max_seconds": service.settings.upload_max_seconds,
            "storage": "gcs_private" if service.storage.kind == "gcs" else "server_private_disk",
            "asr_enabled": service.settings.asr_mode == "multi"}


@router.post("", response_model=UploadJob, status_code=201)
def create(project_id: str, payload: UploadInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.create(project_id, payload, user)


@router.get("")
def listing(project_id: str, request: Request, archived: bool = False, user: User = Depends(approved_user)):
    service = request.app.state.jobs
    service.access(project_id, user)
    items = [
        service.snapshot(job)
        for job in service.repo.list(project_id)
        if bool(job.get("archived", False)) == archived
    ]
    return {"items": items}


@router.get("/{job_id}", response_model=UploadJob)
def detail(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.get(project_id, str(job_id), user)


@router.post("/{job_id}/upload-session")
def upload_session(project_id: str, job_id: UUID, payload: UploadSessionInput, request: Request,
                   user: User = Depends(approved_user)):
    return request.app.state.jobs.upload_session(project_id, str(job_id), user, payload.origin)


@router.put("/{job_id}/audio", response_model=UploadJob)
async def chunk(project_id: str, job_id: UUID, request: Request, offset: int = Query(ge=0), user: User = Depends(approved_user)):
    service = request.app.state.jobs
    if service.storage.kind == "gcs":
        raise HTTPException(409, "운영 환경에서는 발급된 GCS 업로드 세션을 사용하세요.")
    job = await run_in_threadpool(service.get, project_id, str(job_id), user, True)
    with service.storage.lock(str(job_id)):
        job = await run_in_threadpool(service.repo.get, project_id, str(job_id))
        if job["status"] != "UPLOADING":
            raise HTTPException(409, "업로드할 수 없는 작업 상태입니다.")
        if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
            raise HTTPException(415, "음성 조각으로 전송하세요.")
        try:
            async with asyncio.timeout(45):
                uploaded = await service.storage.receive(request, job, offset)
        except TimeoutError:
            raise HTTPException(408, "전송 시간이 초과됐습니다. 다시 이어 올리세요.") from None
        return await run_in_threadpool(service.repo.update, job, uploaded_bytes=uploaded)


@router.post("/{job_id}/complete", response_model=UploadJob, status_code=202)
def complete(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.finish(project_id, str(job_id), user)


@router.post("/{job_id}/cancel", response_model=UploadJob)
def cancel(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.cancel(project_id, str(job_id), user)


@router.post("/{job_id}/archive", response_model=UploadJob)
def archive_job(project_id: str, job_id: UUID, payload: RevisionInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.set_archived(project_id, str(job_id), payload.revision, user, True)


@router.post("/{job_id}/restore", response_model=UploadJob)
def restore_job(project_id: str, job_id: UUID, payload: RevisionInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.set_archived(project_id, str(job_id), payload.revision, user, False)


@router.get("/{job_id}/audio")
def audio(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    stage = "job_lookup"
    try:
        service = request.app.state.jobs
        job = service.get(project_id, str(job_id), user)
        stage = "gcs_metadata" if service.storage.kind == "gcs" else "local_file"
        if job["status"] != "READY" or not service.storage.has_original(job):
            raise HTTPException(404, "이 서버에서 원본 음성을 찾을 수 없습니다.")
        stage = "response_headers"
        media = "audio/mpeg" if job["audio"]["format"] == "mp3" else "audio/wav"
        if service.storage.kind == "gcs":
            start, end, status = 0, job["size_bytes"] - 1, 200
            value = request.headers.get("range")
            if value:
                stage = "range_validation"
                try:
                    unit, interval = value.split("=", 1)
                    first, last = interval.split("-", 1)
                    if unit != "bytes" or "," in interval or not first.isascii() or not first.isdigit():
                        raise ValueError()
                    start = int(first)
                    end = int(last) if last else min(start + 4 * 1024 * 1024 - 1, job["size_bytes"] - 1)
                    if not 0 <= start <= end < job["size_bytes"]:
                        raise ValueError()
                    status = 206
                except (ValueError, TypeError):
                    raise HTTPException(416, "지원하지 않는 음성 범위입니다.", headers={"Content-Range": f"bytes */{job['size_bytes']}"}) from None
            stage = "response_headers"
            headers = {"Content-Disposition": f'inline; filename="audio.{job["audio"]["format"]}"',
                       "Content-Length": str(end - start + 1), "Accept-Ranges": "bytes"}
            if status == 206:
                headers["Content-Range"] = f"bytes {start}-{end}/{job['size_bytes']}"
            stage = "stream_open"
            stream = service.storage.stream_original(
                job, start, end, response_status=status
            )
            return StreamingResponse(stream, status_code=status, media_type=media, headers=headers)
        path = service.storage.folder(str(job_id)) / "original.audio"
        stage = "response_headers"
        return FileResponse(path, media_type=media, filename=job["file_name"])
    except HTTPException:
        raise
    except OriginalAudioStreamFailure as error:
        log_original_audio_failure(
            error.stage, error.exception_type, error.http_status, False
        )
        detail = (
            "저장소에 연결할 수 없습니다. 잠시 후 다시 시도하세요."
            if error.http_status == 503
            else "원본 음성을 제공할 수 없습니다."
        )
        return JSONResponse({"detail": detail}, status_code=error.http_status)
    except GoogleAPICallError as error:
        log_original_audio_failure(stage, type(error).__name__, 503, False)
        return JSONResponse(
            {"detail": "저장소에 연결할 수 없습니다. 잠시 후 다시 시도하세요."},
            status_code=503,
        )
    except Exception as error:
        log_original_audio_failure(stage, type(error).__name__, 500, False)
        return JSONResponse(
            {"detail": "원본 음성을 제공할 수 없습니다."}, status_code=500
        )


@router.get("/{job_id}/waveform")
def audio_waveform(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    service = request.app.state.jobs
    job = service.get(project_id, str(job_id), user)
    return waveform(service, job)
