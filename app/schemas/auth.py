"""用户登录和用户管理的 Pydantic 模型。"""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.security.policies import Role


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    organization_slug: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
    )


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(
        min_length=12,
        max_length=128,
    )
    role: Role = Role.VIEWER


class UserView(BaseModel):
    user_id: str
    organization_id: str
    role: Role
    email: EmailStr | None = None


class UserListItem(UserView):
    is_active: bool = True