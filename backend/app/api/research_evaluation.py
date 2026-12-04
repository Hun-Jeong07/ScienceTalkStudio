from typing import Literal
from uuid import UUID
from fastapi import APIRouter,Depends,Query,Request
from fastapi.responses import Response
from app.api.projects import approved_user
from app.api.validation import analysis_slot
from app.schemas.models import User
from app.schemas.research_evaluation import ResearchEvaluationInput

router=APIRouter(prefix='/api/v1/projects/{project_id}/jobs/{job_id}/runs/{run_id}/evaluation',tags=['research evaluation'])


@router.get('/sources')
def sources(project_id:UUID,job_id:UUID,run_id:UUID,request:Request,validation_report_id:UUID|None=None,user:User=Depends(approved_user)):
    with analysis_slot():return request.app.state.evaluation.sources(str(project_id),str(job_id),str(run_id),user,validation_report_id)


@router.post('/preview')
def preview(project_id:UUID,job_id:UUID,run_id:UUID,payload:ResearchEvaluationInput,request:Request,user:User=Depends(approved_user)):
    with analysis_slot():return request.app.state.evaluation.preview(str(project_id),str(job_id),str(run_id),payload,user)


@router.post('/reports',status_code=201)
def create(project_id:UUID,job_id:UUID,run_id:UUID,payload:ResearchEvaluationInput,request:Request,user:User=Depends(approved_user)):
    with analysis_slot():return request.app.state.evaluation.create(str(project_id),str(job_id),str(run_id),payload,user)


@router.get('/reports')
def listing(project_id:UUID,job_id:UUID,run_id:UUID,request:Request,cursor:str=Query('',max_length=4096),user:User=Depends(approved_user)):
    return request.app.state.evaluation.listing(str(project_id),str(job_id),str(run_id),user,cursor)


@router.get('/reports/{report_id}')
def get(project_id:UUID,job_id:UUID,run_id:UUID,report_id:UUID,request:Request,user:User=Depends(approved_user)):
    return request.app.state.evaluation.get(str(project_id),str(job_id),str(run_id),str(report_id),user)


@router.get('/reports/{report_id}/export')
def export(project_id:UUID,job_id:UUID,run_id:UUID,report_id:UUID,request:Request,format:Literal['csv','json','zip','evidence']='json',user:User=Depends(approved_user)):
    service=request.app.state.evaluation;row=service.get(str(project_id),str(job_id),str(run_id),str(report_id),user)
    content,mime=service.export(row,format)
    extension='validation.json' if format=='evidence' else format
    return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="sciencetalk-evaluation-{report_id}.{extension}"'})


@router.get('/reports/{report_id}/validation-evidence')
def evidence(project_id:UUID,job_id:UUID,run_id:UUID,report_id:UUID,request:Request,user:User=Depends(approved_user)):
    return request.app.state.evaluation.evidence(str(project_id),str(job_id),str(run_id),str(report_id),user)
