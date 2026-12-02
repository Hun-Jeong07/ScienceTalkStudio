from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request
from app.api.projects import approved_user
from app.api.science_terms import administrator
from app.schemas.models import User
from app.schemas.retention import PolicyInput, HoldInput, Selection, DeletionInput, DecisionInput

router=APIRouter(prefix='/api/v1',tags=['retention'])


@router.get('/retention-policy')
def policy(request: Request,user: User=Depends(approved_user)):
    return request.app.state.retention.policy()


@router.put('/admin/retention-policy')
def save_policy(payload: PolicyInput,request: Request,user: User=Depends(administrator)):
    return request.app.state.retention.save_policy(payload,user)


@router.get('/admin/retention-policy/history')
def policy_history(request: Request,cursor: str=Query('',max_length=4096),user: User=Depends(administrator)):
    return request.app.state.retention.history(user,cursor)


@router.get('/projects/{project_id}/jobs/{job_id}/retention')
def state(project_id: UUID,job_id: UUID,request: Request,user: User=Depends(approved_user)):
    return request.app.state.retention.state(str(project_id),str(job_id),user)


@router.put('/projects/{project_id}/jobs/{job_id}/retention/hold')
def hold(project_id: UUID,job_id: UUID,payload: HoldInput,request: Request,user: User=Depends(approved_user)):
    return request.app.state.retention.set_hold(str(project_id),str(job_id),payload,user)


@router.get('/projects/{project_id}/jobs/{job_id}/retention/hold/history')
def hold_history(project_id: UUID,job_id: UUID,request: Request,cursor: str=Query('',max_length=4096),user: User=Depends(approved_user)):
    return request.app.state.retention.history(user,cursor,str(project_id),str(job_id))


@router.post('/projects/{project_id}/jobs/{job_id}/retention/preview')
def preview(project_id: UUID,job_id: UUID,payload: Selection,request: Request,user: User=Depends(approved_user)):
    return request.app.state.retention.preview(str(project_id),str(job_id),payload.categories,user)


@router.post('/projects/{project_id}/jobs/{job_id}/deletion-requests',status_code=201)
def create(project_id: UUID,job_id: UUID,payload: DeletionInput,request: Request,user: User=Depends(approved_user)):
    return request.app.state.retention.create_request(str(project_id),str(job_id),payload,user)


@router.get('/projects/{project_id}/jobs/{job_id}/deletion-requests')
def requests(project_id: UUID,job_id: UUID,request: Request,cursor: str=Query('',max_length=4096),user: User=Depends(approved_user)):
    return request.app.state.retention.requests(user,cursor,str(project_id),str(job_id))


@router.post('/projects/{project_id}/jobs/{job_id}/deletion-requests/{request_id}/withdraw')
def withdraw(project_id: UUID,job_id: UUID,request_id: UUID,payload: DecisionInput,request: Request,user: User=Depends(approved_user)):
    from fastapi import HTTPException
    if payload.action!='withdraw': raise HTTPException(422,'이 경로에서는 철회만 할 수 있습니다.')
    return request.app.state.retention.decide(str(project_id),str(job_id),str(request_id),payload,user)


@router.get('/projects/{project_id}/jobs/{job_id}/deletion-requests/{request_id}/history')
def history(project_id: UUID,job_id: UUID,request_id: UUID,request: Request,user: User=Depends(approved_user)):
    return request.app.state.retention.request_history(str(project_id),str(job_id),str(request_id),user)


@router.get('/admin/deletion-requests')
def admin_requests(request: Request,cursor: str=Query('',max_length=4096),user: User=Depends(administrator)):
    return request.app.state.retention.requests(user,cursor)


@router.post('/admin/projects/{project_id}/jobs/{job_id}/deletion-requests/{request_id}/preview')
def admin_preview(project_id: UUID,job_id: UUID,request_id: UUID,request: Request,user: User=Depends(administrator)):
    return request.app.state.retention.preview(str(project_id),str(job_id),[],user,str(request_id))


@router.post('/admin/projects/{project_id}/jobs/{job_id}/deletion-requests/{request_id}/decision')
def decision(project_id: UUID,job_id: UUID,request_id: UUID,payload: DecisionInput,request: Request,user: User=Depends(administrator)):
    from fastapi import HTTPException
    if payload.action=='withdraw': raise HTTPException(422,'요청자가 작업 화면에서 철회해야 합니다.')
    return request.app.state.retention.decide(str(project_id),str(job_id),str(request_id),payload,user)


@router.get('/admin/projects/{project_id}/jobs/{job_id}/deletion-requests/{request_id}/history')
def admin_history(project_id: UUID,job_id: UUID,request_id: UUID,request: Request,user: User=Depends(administrator)):
    return request.app.state.retention.request_history(str(project_id),str(job_id),str(request_id),user,True)
