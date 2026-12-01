from datetime import date
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from app.api.projects import approved_user
from app.api.science_terms import administrator
from app.schemas.models import User
from app.schemas.operations import PolicyUpdate
from app.services.audio_chunks import plan_chunks
import math

router = APIRouter(prefix='/api/v1', tags=['operations'])


@router.get('/admin/operations')
def dashboard(request: Request, month: str = Query(pattern=r'^\d{4}-\d{2}$'), user: User = Depends(administrator)):
    try: date.fromisoformat(month+'-01')
    except ValueError: raise HTTPException(422, '조회할 월을 확인하세요.') from None
    return request.app.state.operations.dashboard(month)


@router.get('/admin/operations/pages')
def pages(request: Request, kind: Literal['jobs', 'runs'], cursor: str = Query('', max_length=4096), limit: int = Query(50, ge=1, le=50), user: User = Depends(administrator)):
    return request.app.state.operations.page(kind, cursor, limit, user)


@router.get('/admin/operations/policy')
def policy(request: Request, user: User = Depends(administrator)):
    return request.app.state.operations.policy()


@router.put('/admin/operations/policy')
def save_policy(payload: PolicyUpdate, request: Request, user: User = Depends(administrator)):
    return request.app.state.operations.save(payload, user)


@router.get('/admin/operations/policy/history')
def history(request: Request, offset: int = Query(0, ge=0, le=10000), limit: int = Query(10, ge=1, le=20), user: User = Depends(administrator)):
    items = request.app.state.operations.repo.history(offset, limit+1)
    return {'items': [{k: v for k, v in item.items() if k != 'fingerprint'} for item in items[:limit]], 'next_offset': offset+limit if len(items)>limit else None}


@router.get('/projects/{project_id}/jobs/{job_id}/cloudflare-estimate')
def estimate(project_id: str, job_id: UUID, request: Request, user: User = Depends(approved_user)):
    jobs = request.app.state.jobs
    job = jobs.get(project_id, str(job_id), user)
    if job['status'] != 'READY' or not job.get('audio'): raise HTTPException(409, '검증이 완료된 음성이 필요합니다.')
    pieces = plan_chunks(math.ceil(job['audio']['duration_seconds']*1000), overlap_ms=0)
    return request.app.state.operations.preflight(job['owner_uid'], pieces)
