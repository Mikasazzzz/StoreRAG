"""面向检索的只读授权范围。

重要：
- RetrievalScope 只能由后端在验证 JWT/用户成员关系后创建。
- 不接受前端传入 allowed_document_ids。
- 搜索接口每次从 PostgreSQL 计算范围；本阶段禁用所有结果缓存。
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.document import Document
from app.security.policies import Principal
from app.services.document_authorization_service import (
    DocumentAuthorizationService,
)


class RetrievalAccessDenied(PermissionError):
    """缺少可信检索权限上下文；默认拒绝检索。"""


@dataclass(frozen=True)
class RetrievalScope:
    actor_id: str
    organization_id: str
    allowed_document_ids: frozenset[str]


def require_retrieval_scope(
    scope: RetrievalScope | None,
) -> frozenset[str]:
    """调用者没有明确提供后端授权范围时，禁止执行检索。"""

    if (
        not isinstance(scope, RetrievalScope)
        or not scope.actor_id
        or not scope.organization_id
        or not isinstance(scope.allowed_document_ids, frozenset)
    ):
        raise RetrievalAccessDenied(
            "检索缺少可信的组织和文档授权范围"
        )

    return scope.allowed_document_ids


def build_retrieval_scope(
    db: Session,
    principal: Principal,
) -> RetrievalScope:
    """根据数据库最新 ACL 计算用户可以用于 RAG 的文档集合。"""

    if (
        not principal.is_active
        or not principal.user_id
        or not principal.organization_id
    ):
        raise RetrievalAccessDenied("当前身份无效")

    authorization = DocumentAuthorizationService(db)

    # 继承文档级 ACL：管理员组织内文档、所有者文档及共享文档。
    statement = (
        authorization.readable_documents_query(principal)
        .with_only_columns(Document.document_id)
        .where(
            Document.organization_id == principal.organization_id,
            Document.status == "indexed",
        )
    )

    allowed_ids = frozenset(
        str(value)
        for value in db.scalars(statement).all()
        if value is not None
    )

    return RetrievalScope(
        actor_id=principal.user_id,
        organization_id=principal.organization_id,
        allowed_document_ids=allowed_ids,
    )
