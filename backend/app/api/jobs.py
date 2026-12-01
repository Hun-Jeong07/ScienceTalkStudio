import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from pydantic import Field

from app.api.projects import approved_user
from app.schemas.jobs import UploadInput, UploadJob
from app.schemas.models import User
from app.schemas.models import StrictModel
from app.services.waveform import waveform

router = APIRouter(prefix="/api/v1/projects/{project_id}/jobs", tags=["audio jobs"])


class SpeechInput(StrictModel):
    vad_mode: int = Field(default=1, ge=0, le=3, strict=True)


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
            "storage": "server_private_disk", "asr_enabled": False}


@router.post("", response_model=UploadJob, status_code=201)
def create(project_id: str, payload: UploadInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.create(project_id, payload, user)


@router.get("")
def listing(project_id: str, request: Request, user: User = Depends(approved_user)):
    service = request.app.state.jobs
    service.access(project_id, user)
    return {"items": [service.snapshot(j) for j in service.repo.list(project_id)]}


@router.get("/{job_id}", response_model=UploadJob)
def detail(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.jobs.get(project_id, str(job_id), user)


@router.put("/{job_id}/audio", response_model=UploadJob)
async def chunk(project_id: str, job_id: UUID, request: Request, offset: int = Query(ge=0), user: User = Depends(approved_user)):
    service = request.app.state.jobs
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


@router.get("/{job_id}/audio")
def audio(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    service = request.app.state.jobs
    job = service.get(project_id, str(job_id), user)
    path = service.storage.folder(str(job_id)) / "original.audio"
    if job["status"] != "READY" or not path.is_file():
        raise HTTPException(404, "이 서버에서 원본 음성을 찾을 수 없습니다.")
    return FileResponse(path, media_type="audio/mpeg" if job["audio"]["format"] == "mp3" else "audio/wav", filename=job["file_name"])


@router.get("/{job_id}/waveform")
def audio_waveform(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    service = request.app.state.jobs
    job = service.get(project_id, str(job_id), user)
    return waveform(service, job)
