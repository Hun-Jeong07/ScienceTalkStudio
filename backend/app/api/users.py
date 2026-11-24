from fastapi import APIRouter, Depends, Query, Request

from app.schemas.models import ApprovalInput, User
from app.security.auth import current_user
from app.security.permissions import require_admin

router = APIRouter(prefix="/api/v1", tags=["users"])


@router.get("/me", response_model=User)
def me(user: User = Depends(current_user)):
    return user


@router.get("/admin/users")
def users(request: Request, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), user: User = Depends(current_user)):
    require_admin(user)
    items = request.app.state.repo.list_users(offset, limit)
    return {"items": [User(**item, mode=request.app.state.settings.auth_mode) for item in items], "next_offset": offset+limit if len(items) == limit else None}


@router.patch("/admin/users/{uid}", response_model=User)
def approve(uid: str, payload: ApprovalInput, request: Request, user: User = Depends(current_user)):
    require_admin(user)
    result = request.app.state.repo.approve_user(user.uid, uid, payload.role)
    return User(**result, mode=request.app.state.settings.auth_mode)
