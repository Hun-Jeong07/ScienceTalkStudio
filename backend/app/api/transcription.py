from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.projects import approved_user
from app.schemas.models import User
from app.schemas.transcription import LiveRunInput, ProviderKey, RunInput, TranscriptionRun

router = APIRouter(prefix="/api/v1/projects/{project_id}/jobs/{job_id}/runs", tags=["transcription"])


@router.post("/cloudflare", response_model=TranscriptionRun, status_code=202)
def cloudflare(project_id: str, job_id: UUID, payload: LiveRunInput, request: Request, user: User = Depends(approved_user)):
    if payload.consent != "cloudflare_authorized_non_student":
        from fastapi import HTTPException
        raise HTTPException(422, "Cloudflare 전사 동의 값이 필요합니다.")
    return request.app.state.transcription.live.create(project_id, str(job_id), payload, user)


@router.post("/multi", response_model=TranscriptionRun, status_code=202)
def multi(project_id: str, job_id: UUID, payload: LiveRunInput, request: Request, user: User = Depends(approved_user)):
    if payload.consent not in {"two_asr_authorized_non_student", "three_asr_authorized_non_student"}:
        from fastapi import HTTPException
        raise HTTPException(422, "Cloudflare·Google 외부 전송 동의가 필요합니다.")
    return request.app.state.transcription.multi.create(project_id, str(job_id), payload, user)


@router.post("", response_model=TranscriptionRun, status_code=202)
def create(project_id: str, job_id: UUID, payload: RunInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.transcription.create(project_id, str(job_id), payload, user)


@router.get("")
def listing(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    return {"items": request.app.state.transcription.list(project_id, str(job_id), user)}


@router.get("/{run_id}", response_model=TranscriptionRun)
def detail(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.transcription.get(project_id, str(job_id), str(run_id), user)


@router.post("/{run_id}/cancel", response_model=TranscriptionRun, status_code=202)
def cancel(project_id: str, job_id: UUID, run_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.transcription.cancel(project_id, str(job_id), str(run_id), user)


@router.get("/{run_id}/results/{provider}")
def result(project_id: str, job_id: UUID, run_id: UUID, provider: ProviderKey, request: Request, user: User = Depends(approved_user)):
    service = request.app.state.transcription
    run = service.get(project_id, str(job_id), str(run_id), user)
    return service.read_result(run, provider)
