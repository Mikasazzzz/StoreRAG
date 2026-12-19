"""KnowFlow 文档模型：支持组织级文件哈希去重。"""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Document(Base):
    __tablename__ = "documents"

    __table_args__ = (
        CheckConstraint(
            "status IN ("
            "'pending', 'processing', 'indexed', "
            "'failed', 'deleting', 'deleted'"
            ")",
            name="ck_documents_status",
        ),
        # 供文档归属表的 (document_id, organization_id) 联合外键引用。
        UniqueConstraint(
            "document_id",
            "organization_id",
            name="uq_documents_id_org",
        ),
        # 只有同一组织的有效文档才参与 SHA-256 去重。
        # 历史文档 organization_id 可能为 NULL，等待人工分配归属。
        Index(
            "uq_documents_active_org_file_hash",
            "organization_id",
            "file_hash",
            unique=True,
            postgresql_where=text(
                "organization_id IS NOT NULL AND "
                "file_hash IS NOT NULL AND "
                "status IN ('pending', 'processing', 'indexed')"
            ),
            sqlite_where=text(
                "organization_id IS NOT NULL AND "
                "file_hash IS NOT NULL AND "
                "status IN ('pending', 'processing', 'indexed')"
            ),
        ),
    )

    document_id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
    )

    # 允许 NULL 仅为迁移尚未归属的历史文档；新上传必须填写组织 ID。
    organization_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("organizations.id"),
        nullable=True,
        index=True,
    )

    filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    file_path: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    file_size: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    file_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )

    total_chunks: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
