# 负责操作 documents 表
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.document import Document


class DocumentRepository:

    def __init__(self, db: Session):
        self.db = db

    # 1. 新增文档记录
    def create(
        self,
        document_id: str,
        filename: str,
        file_path: str,
        file_size: int,
        file_hash: str,
        *,
        organization_id: str,
    ) -> Document:
        """创建带组织归属的文档；由调用方统一提交事务。"""

        if not organization_id:
            raise ValueError("创建文档必须指定 organization_id")

        document = Document(
            document_id=document_id,
            organization_id=organization_id,
            filename=filename,
            file_path=file_path,
            file_size=file_size,
            status="pending",
            file_hash=file_hash,
        )

        self.db.add(document)
        self.db.flush() #flush() 把待执行的 SQL 发送给数据库，但是事务还没有正式提交

        return document

    # 2. 根据文档 ID 查询
    def get_by_id(self, document_id: str) -> Document | None:
        return self.db.get(Document, document_id)

    # 3. 原子领取待处理文档
    def claim_pending(
        self,
        document_id: str,
    ) -> Document | None:
        """把 pending 文档原子地改为 processing，并返回被领取的记录。

        条件更新由数据库一次性完成。两个后台任务同时领取同一文档时，
        只有一个 UPDATE 能匹配 status='pending'，另一个得到 None。
        """

        stmt = (
            update(Document)
            .where(
                Document.document_id == document_id,
                Document.status == "pending",
            )
            .values(
                status="processing",
                error_message=None,
                updated_at=func.now(),
            )
            .returning(Document)
        )

        document = self.db.execute(stmt).scalar_one_or_none()
        self.db.commit()

        return document

    # 4. 查询文档列表
    def list_documents(
        self,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Document]:
        """仅供内部维护使用；不包含用户 ACL，禁止直接作为用户列表接口。"""

        stmt = (
            select(Document)
            .order_by(Document.created_at.desc())
            .offset(offset)
            .limit(limit)
        )

        return list(self.db.scalars(stmt).all())

    # 5. 更新文档状态
    def update_status(
        self,
        document: Document,
        status: str,
        total_chunks: int | None = None,
        error_message: str | None = None,
    ) -> Document:

        document.status = status
        document.error_message = error_message

        if total_chunks is not None:
            document.total_chunks = total_chunks

        self.db.flush()

        return document

    # 6. 仅查询当前组织的已入库重复文档
    def get_indexed_by_hash(
        self,
        file_hash: str,
        *,
        organization_id: str,
    ) -> Document | None:
        """禁止不带组织范围进行全局查重。"""

        if not organization_id:
            raise ValueError("查询重复文档必须指定 organization_id")

        stmt = (
            select(Document)
            .where(
                Document.organization_id == organization_id,
                Document.file_hash == file_hash,
                Document.status == "indexed",
            )
            .limit(1)
        )
        return self.db.scalar(stmt)

    # 7.查询未完成的任务
    def list_unfinished_documents(self) -> list[Document]:
        """查询尚未完成入库的文档。"""
    
        stmt = (
            select(Document)
            .where(
                Document.status.in_([
                    "pending",
                    "processing",
                ])
            )
            .order_by(Document.created_at.asc())
        )
    
        return list(self.db.scalars(stmt).all())

    # 8.任务状态重置
    def reset_processing_to_pending(
    self,
    document_id: str,
    ) -> bool:
        """将中断的 processing 任务重置为 pending。"""
    
        stmt = (
            update(Document)
            .where(
                Document.document_id == document_id,
                Document.status == "processing",
            )
            .values(
                status="pending",
                total_chunks=0,
                error_message=None,
                updated_at=func.now(),
            )
        )
    
        result = self.db.execute(stmt)
    
        return result.rowcount == 1