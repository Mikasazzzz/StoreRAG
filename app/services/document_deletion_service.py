
"""KnowFlow 文档删除：PostgreSQL、FAISS、Neo4j 与原始文件协调清理。"""

import logging
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.repositories.document_repository import DocumentRepository
from app.services.faiss_service import FAISSService

logger = logging.getLogger(__name__)


class DocumentDeletionService:
    def __init__(
        self,
        faiss_service: FAISSService,
        session_factory: sessionmaker,
        graph_store=None,
    ):
        self.faiss_service = faiss_service
        self.session_factory = session_factory
        self.graph_store = graph_store

    def delete_document(self, document_id: str) -> dict:
        """删除文档的向量、图谱与原始文件；数据库记录采用软删除。

        删除过程不是跨库事务。如果中途失败，PostgreSQL 会保留
        deleting 状态；再次调用可继续未完成的清理操作。
        """
        # 1. 读取文档并标记为 deleting。
        with self.session_factory() as db:
            repo = DocumentRepository(db)
            document = repo.get_by_id(document_id)

            if document is None:
                raise ValueError("文档不存在")

            if document.status == "deleted":
                return {
                    "document_id": document_id,
                    "status": "deleted",
                }

            if document.status not in ("indexed", "deleting"):
                raise ValueError("当前文档状态不允许删除")

            file_path = Path(document.file_path)

            try:
                repo.update_status(document, "deleting")
                db.commit()
            except Exception:
                db.rollback()
                raise

        try:
            # 2. 先隐藏图中的文档。即使图中没有该文档，也可以安全调用。
            if self.graph_store is not None:
                self.graph_store.set_ready(document_id, False)

            # 3. 删除 FAISS 中的 Chunk。不存在索引时视为已经清理。
            #    has_index() 遇到损坏索引会抛异常，不会误报成功。
            if self.faiss_service.has_index():
                deleted_chunks = self.faiss_service.delete_document(
                    document_id
                )
            else:
                deleted_chunks = 0

            # 4. 删除该文档贡献的图谱事实、Chunk 和 SourceDoc。
            #    不删除可能被其他文档复用的 Entity 节点。
            if self.graph_store is not None:
                self.graph_store.delete_document(document_id)

            # 5. 两种索引都清理成功后才删除原始文件。
            file_path.unlink(missing_ok=True)

            # 6. 最后提交 PostgreSQL 的软删除状态。
            with self.session_factory() as db:
                repo = DocumentRepository(db)
                document = repo.get_by_id(document_id)

                if document is None:
                    raise RuntimeError("删除过程中数据库记录丢失")

                try:
                    repo.update_status(document, "deleted")
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

        except Exception:
            logger.exception(
                "文档 %s 删除中断，保持 deleting 状态；可重试清理",
                document_id,
            )
            raise

        logger.info(
            "文档 %s 删除成功，清理 FAISS Chunk 数量：%s",
            document_id,
            deleted_chunks,
        )
        return {
            "document_id": document_id,
            "status": "deleted",
            "deleted_chunks": deleted_chunks,
        }