"""OIDC-only Cloud Tasks handlers. Firebase user tokens are not accepted here."""

from uuid import UUID

from fastapi import APIRouter, Header, Request

from app.schemas.models import StrictModel

router = APIRouter(prefix="/internal/tasks", tags=["internal tasks"])


class AudioTask(StrictModel):
    project_id: str
    job_id: UUID


class TranscriptionTask(AudioTask):
    run_id: UUID


def authenticate(request, authorization):
    request.app.state.task_auth.verify(authorization)


@router.post("/audio-validation")
def audio_validation(payload: AudioTask, request: Request, authorization: str | None = Header(default=None)):
    authenticate(request, authorization)
    job = request.app.state.jobs.process_cloud_validation(payload.project_id, str(payload.job_id))
    return {"status": job["status"]}


@router.post("/transcription")
def transcription(payload: TranscriptionTask, request: Request, authorization: str | None = Header(default=None)):
    authenticate(request, authorization)
    run = request.app.state.transcription.process_cloud_task(
        payload.project_id, str(payload.job_id), str(payload.run_id)
    )
    return {"status": run["status"]}

