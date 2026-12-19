
"""文档上传、状态管理、FAISS + Neo4j 知识图谱入库。"""

import logging
from pathlib import Path

from fastapi import HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.index_lock import faiss_index_lock
from app.repositories.document_repository import DocumentRepository
from app.services.document_pipeline import DocumentPipeline
from app.services.document_service import DocumentService
from app.services.faiss_service import FAISSService
from app.security.policies import Action, Principal, is_allowed
from app.services.document_authorization_service import (
    DocumentAuthorizationService,
)

logger = logging.getLogger(__name__)


class DocumentIngestionService:
    def __init__(
        self,
        document_service=None,
        pipeline=None,
        faiss_service=None,
        session_factory=None,
        graph_indexer=None,
    ):
        self.document_service = document_service or DocumentService()
        self.pipeline = pipeline or DocumentPipeline()
        self.faiss_service = faiss_service or FAISSService(
            index_dir=get_settings().FAISS_INDEX_DIR
        )
        self.session_factory = session_factory
        self.graph_indexer = graph_indexer

    def _find_duplicate(
        self,
        file_hash: str,
        actor: Principal,
    ) -> dict | None:
        """只在当前组织内查重；没有读取权限时不泄露原文档信息。"""

        with self.session_factory() as db:
            repo = DocumentRepository(db)
            document = repo.get_indexed_by_hash(
                file_hash,
                organization_id=actor.organization_id,
            )
            if document is None:
                return None

            authorization = DocumentAuthorizationService(db)
            if not authorization.allowed(
                actor,
                Action.READ_DOCUMENT,
                document.document_id,
            ):
                # 相同组织的私有文件已存在：不能复用，也不能泄露其详情。
                raise HTTPException(
                    status_code=409,
                    detail="当前无法创建或复用该文档",
                )

            return {
                "document_id": document.document_id,
                "filename": document.filename,
                "total_chunks": document.total_chunks,
            }

    @staticmethod
    async def _remove_file(file_path: Path) -> None:
        await run_in_threadpool(file_path.unlink, missing_ok=True)

    @staticmethod
    def _duplicate_conflict(exc: IntegrityError, message: str) -> None:
        """仅把组织级唯一索引冲突转成 409，其他错误继续上抛。"""

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )
        # SQLite 测试使用的异常没有 PostgreSQL 的 diag.constraint_name。
        sqlite_unique_conflict = (
            "UNIQUE constraint failed: "
            "documents.organization_id, documents.file_hash"
        ) in str(exc.orig)

        if (
            constraint_name == "uq_documents_active_org_file_hash"
            or sqlite_unique_conflict
        ):
            raise HTTPException(
                status_code=409,
                detail=message,
            ) from exc

    async def prepare_upload(
        self,
        file: UploadFile,
        *,
        actor: Principal,
    ) -> dict:
        """带可信用户身份上传，并原子创建文档记录和 ACL。"""

        if self.session_factory is None:
            raise RuntimeError("后台入库需要配置数据库")

        # 此身份必须由 FastAPI 的 get_current_principal() 提供。
        if not is_allowed(actor, Action.UPLOAD_DOCUMENT):
            raise HTTPException(
                status_code=403,
                detail="当前用户无权上传文档",
            )

        saved_file = await self.document_service.save_upload(file)
        document_id = saved_file["document_id"]
        file_path = Path(saved_file["path"])

        try:
            file_hash = await run_in_threadpool(
                self.document_service.calculate_file_hash, file_path
            )
            duplicate = await run_in_threadpool(
                self._find_duplicate, file_hash, actor
            )
            if duplicate is not None:
                await self._remove_file(file_path)
                return {**duplicate, "status": "duplicate"}

            await run_in_threadpool(
                self._create_document_record, saved_file, file_hash, actor
            )

        except IntegrityError as exc:
            await self._remove_file(file_path)
            self._duplicate_conflict(exc, "该文档已经存在或正在处理")
            raise
        except Exception:
            await self._remove_file(file_path)
            raise

        return {
            "document_id": document_id,
            "filename": saved_file["filename"],
            "status": "pending",
        }

    def _process_and_index(self, file_path: Path, document_id: str) -> int:
        """切分文本、预写入未发布图谱、保存 FAISS；不负责发布图谱。"""
        chunks = self.pipeline.process(file_path, document_id)
        if not chunks:
            raise ValueError("文档没有可用的文本内容")

        # PostgreSQL 先记录预期的 Chunk 数量，便于后台恢复检查。
        if self.session_factory is not None:
            self._update_document_status(
                document_id, "processing", total_chunks=len(chunks)
            )

        # 构图失败视为整个文档入库失败；此时 Neo4j 的 ready 为 false。
        if self.graph_indexer is not None:
            self.graph_indexer.index_document(document_id, chunks)

        with faiss_index_lock:
            try:
                if self.faiss_service.has_index():
                    self.faiss_service.load_index()
                    self.faiss_service.add_chunks(chunks)
                else:
                    index_dir = self.faiss_service.index_dir
                    if (
                        (index_dir / "CURRENT").exists()
                        or (index_dir / "index.faiss").exists()
                        or (index_dir / "index.pkl").exists()
                    ):
                        raise RuntimeError("FAISS 索引不完整或不可用")
                    self.faiss_service.build_index(chunks)

                # 保存版本并通过 CURRENT 发布到磁盘。
                self.faiss_service.save_index()
            except Exception:
                # 恢复内存到最后一个成功写入的 CURRENT 版本。
                self.faiss_service.vector_store = None
                self.faiss_service._index_signature = None
                try:
                    if self.faiss_service.has_index():
                        self.faiss_service.load_index()
                except Exception:
                    self.faiss_service.vector_store = None
                    self.faiss_service._index_signature = None
                    logger.exception("恢复 FAISS 已发布版本时失败")
                raise

        return len(chunks)

    def _finish_indexing(self, document_id: str, total_chunks: int) -> None:
        """FAISS 成功后更新 PostgreSQL，再让 Neo4j 图谱可查询。"""
        if self.session_factory is not None:
            self._update_document_status(
                document_id,
                "indexed",
                total_chunks=total_chunks,
            )

        # PostgreSQL indexed 已提交后才发布图谱。
        if self.graph_indexer is not None:
            self.graph_indexer.publish_document(document_id)

    def _rollback_failed_document(self, document_id: str) -> bool:
        """尽力清理两个索引；返回是否全部清理成功。

        Neo4j/FAISS/PostgreSQL 不共享事务；清理失败时必须保留
        日志和原始文件，供后续人工或恢复任务修复。
        """
        cleaned = True

        # 先撤掉 Neo4j 图谱，避免图路径继续引用失败文档。
        if self.graph_indexer is not None:
            try:
                self.graph_indexer.delete_document(document_id)
            except Exception:
                cleaned = False
                logger.exception("回滚 Neo4j 文档 %s 失败", document_id)

        # 即使 FAISS 已切换 CURRENT，也按 document_id 进行补偿删除。
        try:
            with faiss_index_lock:
                if self.faiss_service.has_index():
                    self.faiss_service.delete_document(document_id)
        except Exception:
            cleaned = False
            logger.exception("回滚 FAISS 文档 %s 失败", document_id)

        return cleaned

    def _handle_ingestion_failure(
        self, document_id: str, file_path: Path, exc: Exception
    ) -> None:
        """统一处理后台任务失败，不掩盖原始异常。"""
        cleaned = self._rollback_failed_document(document_id)

        if self.session_factory is not None:
            try:
                self._update_document_status(
                    document_id, "failed", error_message=str(exc)
                )
            except Exception:
                logger.exception("更新文档 %s 的失败状态时出错", document_id)
                cleaned = False

        if cleaned:
            try:
                file_path.unlink(missing_ok=True)
            except Exception:
                logger.exception("删除失败的原始文件 %s 时出错", file_path)
        else:
            logger.error(
                "文档 %s 索引回滚未完全成功，原始文件保留在 %s，"
                "需要执行一致性修复",
                document_id,
                file_path,
            )

    def process_document(self, document_id: str) -> None:
        """FastAPI BackgroundTasks 的同步文档入库入口。"""
        if self.session_factory is None:
            raise RuntimeError("后台入库需要配置数据库")

        # 原子领取：pending -> processing，同一文档只能被领取一次。
        with self.session_factory() as db:
            repo = DocumentRepository(db)
            document = repo.claim_pending(document_id)
            if document is None:
                logger.info("文档 %s 已被领取或非 pending，跳过", document_id)
                return
            file_path = Path(document.file_path)

        try:
            total_chunks = self._process_and_index(file_path, document_id)
            self._finish_indexing(document_id, total_chunks)
        except Exception as exc:
            self._handle_ingestion_failure(document_id, file_path, exc)
            logger.exception("后台文档 %s 入库失败", document_id)
            return

        logger.info("文档 %s 已入库（%s 个 Chunk）", document_id, total_chunks)

    async def ingest(self, file: UploadFile) -> dict:
        """兼容无 PostgreSQL 的旧测试入口；禁止绕过数据库 ACL。"""

        if self.session_factory is not None:
            raise RuntimeError(
                "数据库模式下禁止无身份 ingest()；"
                "请使用 prepare_upload(file, actor=principal)"
            )

        saved_file = await self.document_service.save_upload(file)
        document_id = saved_file["document_id"]
        file_path = Path(saved_file["path"])

        # 保留原有无数据库测试路径的文件哈希失败清理行为。
        try:
            await run_in_threadpool(
                self.document_service.calculate_file_hash,
                file_path,
            )
        except Exception:
            await self._remove_file(file_path)
            raise

        try:
            total_chunks = await run_in_threadpool(
                self._process_and_index,
                file_path,
                document_id,
            )
            await run_in_threadpool(
                self._finish_indexing,
                document_id,
                total_chunks,
            )
        except Exception as exc:
            await run_in_threadpool(
                self._handle_ingestion_failure,
                document_id,
                file_path,
                exc,
            )
            raise

        return {
            "document_id": document_id,
            "filename": saved_file["filename"],
            "size": saved_file["size"],
            "status": "indexed",
            "total_chunks": total_chunks,
        }

    def _create_document_record(
        self,
        saved_file: dict,
        file_hash: str,
        actor: Principal,
    ) -> None:
        """同一数据库事务内写入 Document 和 DocumentAccessScope。"""

        with self.session_factory() as db:
            repo = DocumentRepository(db)
            authorization = DocumentAuthorizationService(db)
            try:
                repo.create(
                    document_id=saved_file["document_id"],
                    filename=saved_file["filename"],
                    file_path=saved_file["path"],
                    file_size=saved_file["size"],
                    file_hash=file_hash,
                    organization_id=actor.organization_id,
                )
                authorization.register_document(
                    actor=actor,
                    document_id=saved_file["document_id"],
                )
                db.commit()
            except Exception:
                db.rollback()
                raise

    def _update_document_status(
        self,
        document_id: str,
        status: str,
        total_chunks: int | None = None,
        error_message: str | None = None,
    ) -> None:
        with self.session_factory() as db:
            repo = DocumentRepository(db)
            try:
                document = repo.get_by_id(document_id)
                if document is None:
                    raise ValueError("数据库中不存在该文档")
                repo.update_status(
                    document=document,
                    status=status,
                    total_chunks=total_chunks,
                    error_message=error_message,
                )
                db.commit()
            except Exception:
                db.rollback()
                raise

    def count_document_chunks(self, document_id: str) -> int:
        """统计当前 FAISS 索引中指定 document_id 的 Chunk 数量。"""
        with faiss_index_lock:
            if not self.faiss_service.has_index():
                return 0
            self.faiss_service.load_index()
            return sum(
                1
                for doc in self.faiss_service.vector_store.docstore._dict.values()
                if doc.metadata.get("document_id") == document_id
            )