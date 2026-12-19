"""登录、当前用户以及管理员创建用户。"""

from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.identity import (
    Membership,
    Organization,
    User,
)
from app.schemas.auth import (
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserListItem,
    UserView,
)
from app.security.auth import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.security.dependencies import get_current_principal
from app.security.policies import (
    Action,
    Principal,
    Role,
    is_allowed,
)


router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)


def invalid_credentials() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="账号、密码或组织不正确",
    )


# ============================================================
# 1. 用户登录
# ============================================================

@router.post(
    "/login",
    response_model=TokenResponse,
)
def login(
    data: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    email = str(data.email).strip().lower()

    # 从 PostgreSQL 查询用户。
    user = db.scalar(
        select(User).where(
            User.email == email
        )
    )

    # 校验密码。
    if (
        user is None
        or not verify_password(
            data.password,
            user.password_hash,
        )
    ):
        raise invalid_credentials()

    # 查询组织。
    org = db.scalar(
        select(Organization).where(
            Organization.slug == data.organization_slug
        )
    )

    if (
        org is None
        or not org.is_active
        or not user.is_active
    ):
        raise invalid_credentials()

    # 查询用户在该组织中的成员资格。
    member = db.get(
        Membership,
        (user.id, org.id),
    )

    if (
        member is None
        or not member.is_active
    ):
        raise invalid_credentials()

    # 只有身份和成员资格都有效，才签发 JWT。
    token = create_access_token(
        user_id=user.id,
        organization_id=org.id,
        auth_version=user.auth_version,
        settings=settings,
    )

    return TokenResponse(
        access_token=token,
        expires_in=settings.JWT_ACCESS_MINUTES * 60,
    )


# ============================================================
# 2. 获取当前已登录用户
# ============================================================

@router.get(
    "/me",
    response_model=UserView,
)
def me(
    current: Principal = Depends(
        get_current_principal
    ),
    db: Session = Depends(get_db),
):
    user = db.get(User, current.user_id)

    return UserView(
        user_id=current.user_id,
        organization_id=current.organization_id,
        role=current.role,
        email=user.email,
    )


# ============================================================
# 3. 组织管理员查看成员
# ============================================================

@router.get(
    "/users",
    response_model=list[UserListItem],
)
def list_users(
    current: Principal = Depends(
        get_current_principal
    ),
    db: Session = Depends(get_db),
):
    if not is_allowed(current, Action.MANAGE_USERS):
        raise HTTPException(
            status_code=403,
            detail="只有管理员可以查看组织成员",
        )

    rows = db.execute(
        select(User, Membership)
        .join(
            Membership,
            Membership.user_id == User.id,
        )
        .where(
            Membership.organization_id
            == current.organization_id
        )
        .order_by(User.email.asc())
    ).all()

    return [
        UserListItem(
            user_id=user.id,
            organization_id=current.organization_id,
            role=Role(membership.role),
            email=user.email,
            is_active=user.is_active and membership.is_active,
        )
        for user, membership in rows
    ]


# ============================================================
# 4. 组织管理员创建用户
# ============================================================

@router.post(
    "/users",
    response_model=UserView,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    data: UserCreate,
    current: Principal = Depends(
        get_current_principal
    ),
    db: Session = Depends(get_db),
):
    # 使用上一阶段实现的统一权限规则。
    if not is_allowed(
        current,
        Action.MANAGE_USERS,
    ):
        raise HTTPException(
            status_code=403,
            detail="只有管理员可以创建用户",
        )

    # 不允许请求体自行指定 organization_id。
    # 新用户只加入当前管理员所属的组织。
    user = User(
        id=uuid4().hex,
        email=str(data.email).strip().lower(),
        password_hash=hash_password(data.password),
    )

    member = Membership(
        user_id=user.id,
        organization_id=current.organization_id,
        role=data.role.value,
        is_active=True,
    )

    db.add_all([user, member])

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="账号已存在",
        ) from exc

    return UserView(
        user_id=user.id,
        organization_id=current.organization_id,
        role=data.role,
        email=user.email,
    )