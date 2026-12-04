from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from app.api.projects import approved_user
from app.api.validation import analysis_slot
from app.schemas.models import User
from app.schemas.validation_pipeline import PipelineInput, PipelineSave

router=APIRouter(prefix='/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/validation',tags=['validation pipeline'])


@router.post('/preview')
def preview(project_id:UUID,job_id:UUID,run_id:UUID,payload:PipelineInput,request:Request,user:User=Depends(approved_user)):
    with analysis_slot(): return request.app.state.pipeline.preview(str(project_id),str(job_id),str(run_id),payload,user)


@router.post('/reports',status_code=201)
def create(project_id:UUID,job_id:UUID,run_id:UUID,payload:PipelineSave,request:Request,user:User=Depends(approved_user)):
    with analysis_slot(): return request.app.state.pipeline.create(str(project_id),str(job_id),str(run_id),payload,user)


@router.get('/reports')
def listing(project_id:UUID,job_id:UUID,run_id:UUID,request:Request,cursor:str=Query('',max_length=4096),user:User=Depends(approved_user)):
    return request.app.state.pipeline.listing(str(project_id),str(job_id),str(run_id),user,cursor)


@router.get('/reports/{report_id}')
def get(project_id:UUID,job_id:UUID,run_id:UUID,report_id:UUID,request:Request,user:User=Depends(approved_user)):
    return request.app.state.pipeline.get(str(project_id),str(job_id),str(run_id),str(report_id),user)


@router.get('/reports/{report_id}/export')
def export(project_id:UUID,job_id:UUID,run_id:UUID,report_id:UUID,request:Request,format:Literal['json','csv']='json',user:User=Depends(approved_user)):
    service=request.app.state.pipeline;row=service.get(str(project_id),str(job_id),str(run_id),str(report_id),user)
    content,mime=service.export(row,format)
    return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="sciencetalk-validation-{report_id}.{format}"'})
