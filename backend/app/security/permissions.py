from fastapi import HTTPException


def require_approved(user):
    if not user.approved or user.role == "pending":
        raise HTTPException(403, "관리자 승인 대기 중입니다.")
    return user


def require_creator(user):
    require_approved(user)
    if user.role not in {"researcher", "admin"}:
        raise HTTPException(403, "프로젝트 생성 권한이 없습니다.")


def require_admin(user):
    require_approved(user)
    if user.role != "admin":
        raise HTTPException(403, "관리자 권한이 필요합니다.")


def project_access(project, uid, owner_only=False):
    if not project or (project["owner_uid"] != uid and (owner_only or uid not in project.get("collaborator_uids", []))):
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    return project


def check_revision(project, revision):
    if project.get("revision", 1) != revision:
        raise HTTPException(409, "프로젝트가 변경되었습니다. 다시 열어 주세요.")
