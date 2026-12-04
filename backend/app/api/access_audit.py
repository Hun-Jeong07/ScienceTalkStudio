from typing import Literal
from fastapi import APIRouter, Depends, Query, Request
from app.api.projects import approved_user
from app.api.science_terms import administrator
from app.schemas.models import User

router=APIRouter(prefix='/api/v1',tags=['access audit'])
View=Literal['all','denied','errors','pending']


@router.get('/access-audit/mine')
def mine(request:Request, view:View='all', cursor:str=Query('',max_length=3000),
         limit:int=Query(20,ge=1,le=50), user:User=Depends(approved_user)):
    return request.app.state.access_audit.listing(user,False,cursor,view,limit)


@router.get('/admin/access-audit')
def administration(request:Request, view:View='all', cursor:str=Query('',max_length=3000),
                   limit:int=Query(20,ge=1,le=50), user:User=Depends(administrator)):
    return request.app.state.access_audit.listing(user,True,cursor,view,limit)
