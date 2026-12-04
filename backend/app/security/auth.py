from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.schemas.models import User

bearer = HTTPBearer(auto_error=False)


MOCK_IDENTITIES = {
    "mock-researcher": ("local-researcher", "연구자", "researcher"),
    "mock-other": ("local-other", "다른 연구자", "researcher"),
    "mock-admin": ("local-admin", "관리자", "admin"),
    "mock-pending": ("local-pending", "신규 연구자", "pending"),
}


def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    if not credentials:
        raise HTTPException(401, "로그인이 필요합니다.")
    settings = request.app.state.settings
    initial_role = "pending"
    try:
        if settings.auth_mode == "mock":
            uid, name, initial_role = MOCK_IDENTITIES[credentials.credentials]
            claims = {"uid": uid, "name": name, "email": f"{uid}@example.invalid"}
        else:
            claims = request.app.state.identity.verify(credentials.credentials)
            uid = claims["uid"]
            if uid in settings.bootstrap_admin_uids:
                initial_role = "admin"
        uid = claims["uid"]
        if not isinstance(uid, str) or not uid or "/" in uid or len(uid) > 128:
            raise ValueError("잘못된 사용자 ID")
    except HTTPException:
        raise
    except Exception:
        # 토큰과 SDK 예외 본문은 응답이나 로그에 노출하지 않는다.
        raise HTTPException(401, "로그인이 만료되었거나 유효하지 않습니다.") from None
    request.app.state.request_limits.before_profile(request, uid)
    profile = request.app.state.repo.ensure_user(claims, initial_role)
    user = User(**profile, mode=settings.auth_mode)
    request.state.audit_identity = {'uid':user.uid,'role':user.role,'approved':user.approved}
    request.app.state.access_audit.bind(request)
    return user
