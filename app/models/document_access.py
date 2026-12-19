"""KnowFlow 文档级 ACL 数据模型。

配套依赖：
- app.models.document.Document，含 organization_id 和 uq_documents_id_org
- app.models.identity.Organization / User / Membership

这里的复合外键用于在数据库层防止跨组织文档授权。
"""

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DocumentAccessScope(Base):
    """文档归属：一个文档归属于一个组织和一个所有者。"""

    __tablename__ = "document_access_scopes"

    __table_args__ = (
        # 便于 DocumentReadGrant 复合外键引用文档与组织。
        UniqueConstraint(
            "document_id",
            "organization_id",
            name="uq_doc_scope_org",
        ),
        # 文档主表与 ACL 记录的 organization_id 必须相同。
        ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["documents.document_id", "documents.organization_id"],
            ondelete="CASCADE",
            name="fk_document_scope_document_org",
        ),
        # 文档所有者必须是该组织的成员。
        ForeignKeyConstraint(
            ["owner_id", "organization_id"],
            ["memberships.user_id", "memberships.organization_id"],
            name="fk_doc_scope_owner_membership",
        ),
    )

    document_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("documents.document_id", ondelete="CASCADE"),
        primary_key=True,
    )

    organization_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("organizations.id"),
        nullable=False,
        index=True,
    )

    owner_id: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class DocumentReadGrant(Base):
    """文档读取授权：文档和被授权用户必须处于同一组织。"""

    __tablename__ = "document_read_grants"

    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "organization_id"],
            [
                "document_access_scopes.document_id",
                "document_access_scopes.organization_id",
            ],
            ondelete="CASCADE",
            name="fk_doc_grant_same_scope",
        ),
        ForeignKeyConstraint(
            ["reader_id", "organization_id"],
            ["memberships.user_id", "memberships.organization_id"],
            name="fk_doc_grant_same_org_member",
        ),
    )

    document_id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
    )

    reader_id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
    )

    organization_id: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    granted_by: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("users.id"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
