"""RAG 请求结束时，复核最新用户状态和 ACL。"""

from sqlalchemy.orm import Session

from app.models.identity import User, Organization, Membership
from app.security.policies import Principal
from app.services.retrieval_acl_service import (
    RetrievalScope,
    build_retrieval_scope,
    require_retrieval_scope,
)


class RetrievalPermissionChanged(PermissionError):
    """问答期间用户身份或可读文档范围发生变化。"""


def verify_scope_unchanged(
    db: Session,
    principal: Principal,
    original_scope: RetrievalScope,
) -> None:
    """返回答案前重新查数据库；发生变化即拒绝输出。"""

    require_retrieval_scope(original_scope)
    db.expire_all()

    user = db.get(User, principal.user_id)
    organization = db.get(Organization, principal.organization_id)
    member = db.get(
        Membership,
        (principal.user_id, principal.organization_id),
    )

    if (
        user is None
        or not user.is_active
        or organization is None
        or not organization.is_active
        or member is None
        or not member.is_active
        or member.role != principal.role.value
    ):
        raise RetrievalPermissionChanged(
            "用户身份或组织角色发生变化，请重新登录后重试"
        )

    current_scope = build_retrieval_scope(db, principal)
    if (
        original_scope.actor_id != current_scope.actor_id
        or original_scope.organization_id != current_scope.organization_id
        or original_scope.allowed_document_ids
        != current_scope.allowed_document_ids
    ):
        raise RetrievalPermissionChanged(
            "知识库权限发生变化，请重新发起提问"
        )
