"""
检查 PostgreSQL 和 FAISS 是否一致。
"""


from app.repositories.document_repository import DocumentRepository

from sqlalchemy import update, func
from app.models.document import Document

import logging

from pathlib import Path

logger = logging.getLogger(__name__)


class DocumentReconciliationService:

    def __init__(
        self,
        faiss_service,
        session_factory,
    ):
        self.faiss_service = faiss_service
        self.session_factory = session_factory

    def recover_unfinished_documents(
    self,
    ingestion_service,
) -> None:
        """在服务启动时恢复未完成的入库任务。"""
    
        with self.session_factory() as db:
            repo = DocumentRepository(db)
    
            documents = [
                {
                    "document_id": doc.document_id,
                    "status": doc.status,
                }
                for doc in repo.list_unfinished_documents()
            ]
    
        for document in documents:
    
            document_id = document["document_id"]
            status = document["status"]
    
            try:
                # 1. 尚未开始处理的任务
                if status == "pending":
    
                    ingestion_service.process_document(
                        document_id
                    )
    
                # 2. 执行过程中中断的任务
                elif status == "processing":
    
                    report = self.inspect_document(document_id)
    
                    # 向量完整：只恢复数据库状态
                    if report["is_consistent"]:
    
                        self.recover_indexed_status(
                            document_id,
                            maintenance_mode=True,
                        )
    
                    # 向量不完整：尝试安全重试
                    else:
    
                        retried = self.retry_interrupted_document(
                            document_id,
                            ingestion_service,
                        )
    
                        if not retried:
                            logger.warning(
                                "文档 %s 不满足安全重试条件",
                                document_id,
                            )
    
            except Exception:
                logger.exception(
                    "恢复文档 %s 失败",
                    document_id,
                )

    def retry_interrupted_document(
    self,
    document_id: str,
    ingestion_service,
) -> bool:
        """在独占的启动恢复阶段清理残留向量并重试入库。"""
    
        # 1. 查询文档记录
        with self.session_factory() as db:
            repo = DocumentRepository(db)
            document = repo.get_by_id(document_id)
    
            if document is None:
                return False
    
            if document.status != "processing":
                return False
    
            file_path = Path(document.file_path)
    
        # 2. 确认原始文件存在
        if not file_path.is_file():
            return False
    
        # 3. 检查 FAISS 中的残留向量
        actual_count = self.faiss_service.count_document_chunks(
            document_id
        )
    
        # 4. 如果存在残留向量，先删除
        if actual_count > 0:
            self.faiss_service.delete_document(document_id)
    
            logger.info(
                "已清理文档 %s 的残留向量",
                document_id,
            )
    
        # 5. 确认向量已经全部清理
        remaining_count = self.faiss_service.count_document_chunks(
            document_id
        )
    
        if remaining_count != 0:
            return False
    
        # 6. 将 processing 重置为 pending
        with self.session_factory() as db:
            repo = DocumentRepository(db)
    
            reset_success = repo.reset_processing_to_pending(
                document_id
            )
    
            if not reset_success:
                return False
    
            db.commit()
    
        # 7. 重新执行入库
        ingestion_service.process_document(document_id)
    
        return True