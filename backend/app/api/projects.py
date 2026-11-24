from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.schemas.models import InviteInput, Project, ProjectInput, ProjectUpdate, RevisionInput, User
from app.security.auth import current_user
from app.security.permissions import project_access, require_approved, require_creator

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


def approved_user(user: User = Depends(current_user)):
    return require_approved(user)


@router.get("")
def projects(request: Request, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), archived: bool = False, user: User = Depends(approved_user)):
    items = request.app.state.repo.list_projects(user.uid, archived)
    return {"items": items[offset:offset+limit], "total": len(items), "mode": request.app.state.settings.auth_mode}


@router.post("", response_model=Project, status_code=201)
def create_project(payload: ProjectInput, request: Request, user: User = Depends(approved_user)):
    require_creator(user)
    return request.app.state.repo.create_project(user.uid, payload)


@router.get("/{project_id}", response_model=Project)
def project(project_id: str, request: Request, user: User = Depends(approved_user)):
    return request.app.state.repo.get_project(user.uid, project_id)


@router.patch("/{project_id}", response_model=Project)
def update_project(project_id: str, payload: ProjectUpdate, request: Request, user: User = Depends(approved_user)):
    return request.app.state.repo.mutate(user.uid, project_id, payload.revision, payload.model_dump(exclude={"revision"}))


@router.delete("/{project_id}", response_model=Project)
def archive_project(project_id: str, payload: RevisionInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.repo.mutate(user.uid, project_id, payload.revision, {"archived": True})


@router.post("/{project_id}/restore", response_model=Project)
def restore_project(project_id: str, payload: RevisionInput, request: Request, user: User = Depends(approved_user)):
    return request.app.state.repo.mutate(user.uid, project_id, payload.revision, {"archived": False})


@router.get("/{project_id}/members")
def members(project_id: str, request: Request, user: User = Depends(approved_user)):
    repo = request.app.state.repo
    project = repo.get_project(user.uid, project_id)
    return {"items": [{key: member[key] for key in ("uid", "display_name", "email")} for member in repo.members(project)]}


@router.post("/{project_id}/collaborators", response_model=Project)
def invite(project_id: str, payload: InviteInput, request: Request, user: User = Depends(approved_user)):
    repo = request.app.state.repo
    project = project_access(repo.get_project(user.uid, project_id), user.uid, owner_only=True)
    target = repo.find_user(payload.email)
    if not target or not target.get("approved") or target.get("role") == "pending":
        raise HTTPException(400, "승인된 사용자의 이메일을 입력하세요.")
    collaborators = project.get("collaborator_uids", [])
    if target["uid"] != project["owner_uid"] and target["uid"] not in collaborators:
        if len(collaborators) >= 20:
            raise HTTPException(400, "공유 사용자는 최대 20명입니다.")
        collaborators = [*collaborators, target["uid"]]
    return repo.mutate(user.uid, project_id, payload.revision, {"collaborator_uids": collaborators})


@router.delete("/{project_id}/collaborators/{uid}", response_model=Project)
def remove_member(project_id: str, uid: str, payload: RevisionInput, request: Request, user: User = Depends(approved_user)):
    repo = request.app.state.repo
    project = project_access(repo.get_project(user.uid, project_id), user.uid, owner_only=True)
    collaborators = [member for member in project["collaborator_uids"] if member != uid]
    return repo.mutate(user.uid, project_id, payload.revision, {"collaborator_uids": collaborators})
