from fastapi import APIRouter, Depends, Query, Request
from app.api.projects import approved_user
from app.schemas.models import User

router = APIRouter(prefix='/api/v1/dashboard', tags=['dashboard'])


@router.get('/work')
def work(request: Request, archived: bool = False, cursor: str = Query('', max_length=3000),
         limit: int = Query(20, ge=1, le=20), user: User = Depends(approved_user)):
    return request.app.state.dashboard.listing(user, archived, cursor, limit)
