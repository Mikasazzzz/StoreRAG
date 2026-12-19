"""从 JWT 和 PostgreSQL 中解析可信用户身份。"""

from fastapi import Depends, HTTPException
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from jwt.exceptions import InvalidTokenError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.identity import (
    Membership,
    Organization,
    User,
)
from app.security.auth import decode_access_token
from app.security.policies import (
    Action,
    Principal,
    Role,
    is_allowed,
)


_bearer = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="登录状态无效或已过期",
        headers={
            "WWW-Authenticate": "Bearer"
        },
    )


def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        _bearer
    ),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Principal:
    """根据 JWT 和数据库状态确定当前身份。"""

    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
    ):
        raise _unauthorized()

    try:
        claims = decode_access_token(
            credentials.credentials,
            settings=settings,
        )
    except InvalidTokenError as exc:
        raise _unauthorized() from exc

    # 只使用经过验证的 JWT 中的 ID 查询数据库。
    user = db.get(
        User,
        claims["sub"],
    )

    org = db.get(
        Organization,
        claims["org_id"],
    )

    membership = db.get(
        Membership,
        (
            claims["sub"],
            claims["org_id"],
        ),
    )

    if (
        user is None
        or not user.is_active
        or user.auth_version != claims["ver"]
        or org is None
        or not org.is_active
        or membership is None
        or not membership.is_active
    ):
        raise _unauthorized()

    try:
        role = Role(membership.role)
    except ValueError as exc:
        raise _unauthorized() from exc

    return Principal(
        user_id=user.id,
        organization_id=org.id,
        role=role,
        is_active=True,
    )


def get_admin_principal(
    principal: Principal = Depends(get_current_principal),
) -> Principal:
    """要求管理员身份，用于监控与管理类接口。

    普通登录用户返回 403，未登录或会话失效返回 401。
    """

    if not is_allowed(
        principal,
        Action.VIEW_OBSERVABILITY,
    ):
        raise HTTPException(
            status_code=403,
            detail="需要管理员权限",
        )

    return principal