from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.schemas.models import User

bearer = HTTPBearer(auto_error=False)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    # 공개된 개발 토큰이다. 실서비스 인증으로 사용할 수 없으며 운영 모드는 기동 차단한다.
    identities = {"mock-researcher": "local-researcher", "mock-other": "local-other"}
    if not credentials or credentials.credentials not in identities:
        raise HTTPException(401, "로컬 Mock 세션이 필요합니다.")
    return User(uid=identities[credentials.credentials], display_name="로컬 연구자")
