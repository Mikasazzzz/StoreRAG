"""KnowFlow 文档级权限服务。"""

from sqlalchemy import exists, false, select
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_access import (
    DocumentAccessScope,
    DocumentReadGrant,
)
from app.models.identity import Membership, User

from app.security.policies import (
    Action,
    DocumentResource,
    Principal,
    Role,
    is_allowed,
)


class DocumentPermissionDenied(Exception):
    """没有文档权限或文档尚未分配归属。"""


class DocumentAuthorizationService:

    def __init__(self, db: Session):
        self.db = db

    def register_document(
        self,
        actor: Principal,
        document_id: str,
    ) -> None:
        """为新文档登记所有者。

        必须在 DocumentRepository.create() 之后调用，
        并与文档创建使用同一个数据库事务。
        """

        if not is_allowed(
            actor,
            Action.UPLOAD_DOCUMENT,
        ):
            raise DocumentPermissionDenied(
                "没有上传文档的权限"
            )

        document = self.db.get(
            Document,
            document_id,
        )

        if document is None:
            raise ValueError(
                "文档不存在，请先创建并 flush 文档记录"
            )

        existing = self.db.get(
            DocumentAccessScope,
            document_id,
        )

        if existing is not None:
            raise ValueError(
                "文档已经分配过所有者"
            )

        # 复合外键要求 documents.organization_id 与 scope 一致。
        document.organization_id = actor.organization_id

        scope = DocumentAccessScope(
            document_id=document_id,
            organization_id=actor.organization_id,
            owner_id=actor.user_id,
        )

        self.db.add(scope)
        self.db.flush()

    def _resource(
        self,
        document_id: str,
    ) -> DocumentResource | None:
        """读取文档归属以及共享给哪些用户。"""
        scope = self.db.get(
            DocumentAccessScope,
            document_id,
        )

        if scope is None:
            return None

        readers = self.db.scalars(
            select(
                DocumentReadGrant.reader_id
            ).where(
                DocumentReadGrant.document_id
                == document_id,
                DocumentReadGrant.organization_id
                == scope.organization_id,
            )
        ).all()

        return DocumentResource(
            document_id=document_id,
            organization_id=scope.organization_id,
            owner_id=scope.owner_id,
            reader_ids=frozenset(readers),
        )

    def resource(self, document_id: str) -> DocumentResource | None:
        """返回文档 ACL 资源，供 API 生成权限标记。"""

        return self._resource(document_id)

    def allowed(
        self,
        actor: Principal,
        action: Action,
        document_id: str,
    ) -> bool:
        """检查当前用户是否有某项文档权限。"""

        resource = self._resource(document_id)

        # 未登记所有者的文档，默认禁止访问。
        if resource is None:
            return False

        return is_allowed(
            actor,
            action,
            resource,
        )

    def require(
        self,
        actor: Principal,
        action: Action,
        document_id: str,
    ) -> None:
        """没有权限时抛出异常。"""

        if not self.allowed(
            actor,
            action,
            document_id,
        ):
            raise DocumentPermissionDenied(
                "文档不存在或无权访问"
            )

    def grant_read(
        self,
        actor: Principal,
        document_id: str,
        reader_id: str,
    ) -> None:
        """将文档读取权限授予同组织的有效用户。"""

        self.require(
            actor,
            Action.SHARE_DOCUMENT,
            document_id,
        )

        scope = self.db.get(
            DocumentAccessScope,
            document_id,
        )

        member = self.db.get(
            Membership,
            (
                reader_id,
                scope.organization_id,
            ),
        )

        reader = self.db.get(
            User,
            reader_id,
        )

        if (
            member is None
            or not member.is_active
            or reader is None
            or not reader.is_active
        ):
            raise ValueError(
                "只能共享给同一组织的有效成员"
            )

        existing = self.db.get(
            DocumentReadGrant,
            (document_id, reader_id),
        )

        if existing is None:
            self.db.add(
                DocumentReadGrant(
                    document_id=document_id,
                    organization_id=scope.organization_id,
                    reader_id=reader_id,
                    granted_by=actor.user_id,
                )
            )

            self.db.flush()

    def revoke_read(
        self,
        actor: Principal,
        document_id: str,
        reader_id: str,
    ) -> None:
        """撤销某位用户的文档读取权限。"""

        self.require(
            actor,
            Action.SHARE_DOCUMENT,
            document_id,
        )

        grant = self.db.get(
            DocumentReadGrant,
            (document_id, reader_id),
        )

        if grant is not None:
            self.db.delete(grant)
            self.db.flush()

    def readable_documents_query(
        self,
        actor: Principal,
    ):
        """返回经过权限过滤的 SQL 查询。

        以后文档列表 API 可以在此查询上继续进行
        排序、分页，而不是先分页再删除无权限数据。
        """

        stmt = select(Document).join(
            DocumentAccessScope,
            DocumentAccessScope.document_id
            == Document.document_id,
        )

        if (
            not actor.is_active
            or not actor.user_id
            or not actor.organization_id
        ):
            return stmt.where(false())

        stmt = stmt.where(
            DocumentAccessScope.organization_id
            == actor.organization_id
        )

        # 管理员可以读取本组织的全部已登记文档。
        if actor.role == Role.ADMIN:
            return stmt

        # 普通用户：自己拥有或者被分享的文档。
        shared = exists(
            select(1)
            .select_from(DocumentReadGrant)
            .where(
                DocumentReadGrant.document_id
                == Document.document_id,
                DocumentReadGrant.organization_id
                == actor.organization_id,
                DocumentReadGrant.reader_id
                == actor.user_id,
            )
        )

        return stmt.where(
            (
                DocumentAccessScope.owner_id
                == actor.user_id
            )
            | shared
        )