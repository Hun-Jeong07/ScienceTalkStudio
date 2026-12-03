from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request
from app.api.projects import approved_user
from app.schemas.models import User
from app.schemas.study_timing import TimingStart, TimingChange, OwnTimingPause

router=APIRouter(prefix='/api/v1',tags=['study-timing'])
BASE='/projects/{project_id}/jobs/{job_id}/runs/{run_id}/study-sessions'


@router.get(BASE)
def listing(project_id: UUID,job_id: UUID,run_id: UUID,request: Request,cursor: str=Query('',max_length=4096),user: User=Depends(approved_user)):
    return request.app.state.study.listing(str(project_id),str(job_id),str(run_id),user,cursor)


@router.post(BASE,status_code=201)
def start(project_id: UUID,job_id: UUID,run_id: UUID,payload: TimingStart,request: Request,user: User=Depends(approved_user)):
    return request.app.state.study.start(str(project_id),str(job_id),str(run_id),payload,user)


@router.post(BASE+'/{session_id}')
def change(project_id: UUID,job_id: UUID,run_id: UUID,session_id: UUID,payload: TimingChange,request: Request,user: User=Depends(approved_user)):
    return request.app.state.study.change(str(project_id),str(job_id),str(run_id),str(session_id),payload,user)


@router.get(BASE+'/{session_id}/history')
def history(project_id: UUID,job_id: UUID,run_id: UUID,session_id: UUID,request: Request,cursor: str=Query('',max_length=4096),user: User=Depends(approved_user)):
    return request.app.state.study.history(str(project_id),str(job_id),str(run_id),str(session_id),user,cursor)


@router.get('/study-active')
def active(request: Request,user: User=Depends(approved_user)):
    return {'active':request.app.state.study.own_active(user)}


@router.post('/study-active/pause')
def pause(payload: OwnTimingPause,request: Request,user: User=Depends(approved_user)):
    command=TimingChange(request_id=payload.request_id,expected_revision=payload.expected_revision,action='pause')
    return request.app.state.study.change(str(payload.project_id),str(payload.job_id),str(payload.run_id),str(payload.session_id),command,user,True)
