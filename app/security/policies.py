"""统一权限策略。

职责：
1. 检查用户角色和组织范围
2. 检查文档所有权及共享权限
3. 默认拒绝未明确授权的操作

注意：Principal 和 DocumentResource 必须由服务端
从经过验证的用户身份及数据库记录构建。
"""

from dataclasses import dataclass, field
from enum import Enum


class Role(str, Enum):
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class Action(str, Enum):
    MANAGE_USERS = "manage_users"
    VIEW_OBSERVABILITY = "view_observability"
    UPLOAD_DOCUMENT = "upload_document"
    READ_DOCUMENT = "read_document"
    DELETE_DOCUMENT = "delete_document"
    SHARE_DOCUMENT = "share_document"


@dataclass(frozen=True)
class Principal:
    """经过身份认证的当前用户。"""

    user_id: str
    organization_id: str
    role: Role
    is_active: bool = True


@dataclass(frozen=True)
class DocumentResource:
    """从 PostgreSQL 加载的文档权限信息。"""

    document_id: str
    organization_id: str
    owner_id: str

    # 被授予读取权限的用户 ID。
    reader_ids: frozenset[str] = field(
        default_factory=frozenset
    )


def is_allowed(
    principal: Principal,
    action: Action,
    document: DocumentResource | None = None,
) -> bool:
    """统一权限判断：未明确允许则拒绝。"""

    # 禁用用户和无效身份没有任何权限。
    if (
        not principal.is_active
        or not principal.user_id
        or not principal.organization_id
    ):
        return False

    # 用户管理：只有管理员可以操作。
    if action == Action.MANAGE_USERS:
        return principal.role == Role.ADMIN

    # 运行指标与 Trace：只有管理员可以查看。
    if action == Action.VIEW_OBSERVABILITY:
        return principal.role == Role.ADMIN

    # 文档上传：管理员和编辑者。
    if action == Action.UPLOAD_DOCUMENT:
        return principal.role in {
            Role.ADMIN,
            Role.EDITOR,
        }

    # 文档相关操作必须指定目标文档。
    if document is None:
        return False

    # 组织隔离永远优先于角色权限。
    # 即使是管理员，也不能越过组织边界。
    if (
        document.organization_id
        != principal.organization_id
    ):
        return False

    # 管理员可以管理本组织文档。
    if principal.role == Role.ADMIN:
        return action in {
            Action.READ_DOCUMENT,
            Action.DELETE_DOCUMENT,
            Action.SHARE_DOCUMENT,
        }

    is_owner = (
        document.owner_id == principal.user_id
    )

    # 文档读取：所有者或被明确授权的人。
    if action == Action.READ_DOCUMENT:
        return (
            is_owner
            or principal.user_id in document.reader_ids
        )

    # 编辑者只能删除自己的文档。
    if action == Action.DELETE_DOCUMENT:
        return (
            principal.role == Role.EDITOR
            and is_owner
        )

    # 编辑者只能分享自己的文档。
    if action == Action.SHARE_DOCUMENT:
        return (
            principal.role == Role.EDITOR
            and is_owner
        )

    return False