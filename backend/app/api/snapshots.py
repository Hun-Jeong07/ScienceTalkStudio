from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from app.api.projects import approved_user
from app.schemas.models import User
from app.schemas.snapshots import SnapshotInput, SnapshotCancel

router = APIRouter(prefix='/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/snapshots', tags=['snapshots'])


@router.get('')
def listing(project_id: UUID, job_id: UUID, run_id: UUID, request: Request, cursor: str = Query('', max_length=4096), user: User = Depends(approved_user)):
    return request.app.state.snapshots.listing(str(project_id), str(job_id), str(run_id), user, cursor)


@router.post('', status_code=201)
def create(project_id: UUID, job_id: UUID, run_id: UUID, payload: SnapshotInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.snapshots.create(str(project_id), str(job_id), str(run_id), payload, user)


@router.get('/{snapshot_id}')
def get(project_id: UUID, job_id: UUID, run_id: UUID, snapshot_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.snapshots.get(str(project_id), str(job_id), str(run_id), str(snapshot_id), user)


@router.post('/{snapshot_id}/resume')
def resume(project_id: UUID, job_id: UUID, run_id: UUID, snapshot_id: UUID, request: Request, user: User = Depends(approved_user)):
    return request.app.state.snapshots.resume(str(project_id), str(job_id), str(run_id), str(snapshot_id), user)


@router.post('/{snapshot_id}/cancel')
def cancel(project_id: UUID, job_id: UUID, run_id: UUID, snapshot_id: UUID, payload: SnapshotCancel, request: Request, user: User = Depends(approved_user)):
    return request.app.state.snapshots.cancel(str(project_id), str(job_id), str(run_id), str(snapshot_id), payload.expected_revision, user)


@router.get('/{snapshot_id}/history')
def history(project_id: UUID, job_id: UUID, run_id: UUID, snapshot_id: UUID, request: Request, offset: int = Query(0, ge=0, le=5000), limit: int = Query(20, ge=1, le=100), user: User = Depends(approved_user)):
    return request.app.state.snapshots.history(str(project_id), str(job_id), str(run_id), str(snapshot_id), user, offset, limit)


@router.get('/{snapshot_id}/export')
def export(project_id: UUID, job_id: UUID, run_id: UUID, snapshot_id: UUID, request: Request, format: Literal['txt', 'csv', 'json', 'zip'] = 'zip', user: User = Depends(approved_user)):
    content, mime = request.app.state.snapshots.export(str(project_id), str(job_id), str(run_id), str(snapshot_id), user, format)
    return Response(content, media_type=mime, headers={'Content-Disposition': f'attachment; filename="sciencetalk-snapshot-{snapshot_id}.{format}"'})
