"""将 PostgreSQL 可信的文档归属提供给 Neo4j 入库流程。"""

from __future__ import annotations

from typing import Callable

from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_access import DocumentAccessScope


def resolve_document_organization(
    session_factory: Callable[[], Session],
    document_id: str,
) -> str:
    """只有 Document 与 ACL 的组织一致时才允许写入图数据库。

    由 main.py 装配到 GraphIndexService.resolve_document_organization，
    不从客户端 headers 或 Chunk metadata 决定组织归属。
    """

    if not isinstance(document_id, str) or not document_id:
        raise ValueError("document_id 不能为空")

    with session_factory() as db:
        document = db.get(Document, document_id)
        scope = db.get(DocumentAccessScope, document_id)

        if (
            document is None
            or scope is None
            or document.status not in ("pending", "processing", "indexed")
            or not document.organization_id
            or document.organization_id != scope.organization_id
            or not scope.owner_id
        ):
            raise PermissionError(
                "文档缺少可信组织和 ACL 所有者，禁止写入 Neo4j"
            )

        return document.organization_id
