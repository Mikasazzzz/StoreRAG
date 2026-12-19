from threading import Barrier, Event, Lock
from unittest.mock import MagicMock, patch
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from fastapi import UploadFile
from langchain_core.documents import Document
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.document import Document as DocumentRecord
from app.models.document_access import DocumentAccessScope
from app.repositories.document_repository import DocumentRepository
from app.services.bm25_service import BM25Service
from app.services.context_service import ContextService
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.document_pipeline import DocumentPipeline
from app.services.faiss_service import FAISSService
from app.services.hybrid_search_service import HybridSearchService
from app.services.reranker_service import RerankerService
from app.security.policies import Principal
from tests.fakes import (
    FailingPipeline,
    FakeEmbeddingService,
    TemporaryUploadService,
    make_scope,
)


def make_chunks(prefix: str, count: int) -> list[Document]:
    return [
        Document(
            page_content=f"{prefix} 知识片段 {index}",
            metadata={
                "document_id": prefix,
                "chunk_id": f"{prefix}_{index}",
                "source": f"{prefix}.txt",
                "page_number": None,
            },
        )
        for index in range(count)
    ]


def make_upload(content: str, filename: str) -> UploadFile:
    return UploadFile(
        file=BytesIO(content.encode("utf-8")),
        filename=filename,
    )


class IngestionAndIndexTests(unittest.IsolatedAsyncioTestCase):

    async def test_upload_parse_index_and_search_share_one_model(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            upload_dir = root / "uploads"
            upload_dir.mkdir()
            index_dir = root / "index"

            embedding = FakeEmbeddingService()
            faiss_service = FAISSService(
                index_dir=index_dir,
                embedding_service=embedding,
            )
            ingestion = DocumentIngestionService(
                document_service=TemporaryUploadService(upload_dir),
                pipeline=DocumentPipeline(),
                faiss_service=faiss_service,
            )

            first = await ingestion.ingest(
                make_upload(
                    "KnowFlow 支持上传文档并进行向量检索。",
                    "first.txt",
                )
            )
            second = await ingestion.ingest(
                make_upload(
                    "Agentic RAG 会检查检索资料和答案证据。",
                    "second.txt",
                )
            )

            self.assertEqual(first["status"], "indexed")
            self.assertEqual(second["status"], "indexed")
            self.assertIs(faiss_service.embedding_service, embedding)
            self.assertEqual(faiss_service.index_size, 2)
            self.assertEqual(embedding.document_calls, 2)

            hybrid_search_service = HybridSearchService(
                faiss_service=faiss_service,
                bm25_service=BM25Service(),
                reranker_service=RerankerService(enabled=False),
                cache_service=None,
            )
            indexed_ids = {
                str(
                    document.metadata.get("document_id") or ""
                )
                for document in (
                    faiss_service.get_index_snapshot().documents
                )
            }
            context, sources = ContextService(
                hybrid_search_service=hybrid_search_service
            ).build_context_with_sources(
                query="Agentic RAG",
                top_k=2,
                scope=make_scope(*indexed_ids),
            )

            self.assertIn("Agentic RAG", context)
            self.assertEqual(len(sources), 2)


    """
    文档上传成功但解析失败时，磁盘中会留下孤儿文件，要把孤儿文件清除
    该函数测试是否能够清除孤儿文件
    """
    async def test_failed_ingestion_removes_orphan_upload(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            upload_dir = root / "uploads"
            upload_dir.mkdir()

            ingestion = DocumentIngestionService(
                document_service=TemporaryUploadService(upload_dir),
                pipeline=FailingPipeline(),
                faiss_service=FAISSService(
                    index_dir=root / "index",
                    embedding_service=FakeEmbeddingService(),
                ),
            )

            with self.assertRaises(ValueError):
                await ingestion.ingest(
                    make_upload("无法解析的内容", "broken.txt")
                )

            self.assertEqual(list(upload_dir.iterdir()), [])


class DocumentRecordPersistenceTests(unittest.TestCase):
    def test_create_document_record_persists_calculated_hash(self):
        db = MagicMock()

        def fake_get(model, key):
            if model is DocumentAccessScope:
                return None
            return DocumentRecord(
                document_id="document-1",
                filename="knowledge.txt",
                file_path="uploads/document-1.txt",
                file_size=128,
                file_hash="a" * 64,
            )

        db.get.side_effect = fake_get
        session_factory = MagicMock()
        session_factory.return_value.__enter__.return_value = db

        ingestion = DocumentIngestionService(
            document_service=object(),
            pipeline=object(),
            faiss_service=object(),
            session_factory=session_factory,
        )
        saved_file = {
            "document_id": "document-1",
            "filename": "knowledge.txt",
            "path": "uploads/document-1.txt",
            "size": 128,
        }

        with patch(
            "app.services.document_ingestion_service.DocumentRepository"
        ) as repository_class:
            ingestion._create_document_record(
                saved_file,
                "a" * 64,
                Principal(
                    user_id="test-user",
                    organization_id="org-test",
                    role="editor",
                ),
            )

        repository_class.return_value.create.assert_called_once_with(
            document_id="document-1",
            filename="knowledge.txt",
            file_path="uploads/document-1.txt",
            file_size=128,
            file_hash="a" * 64,
            organization_id="org-test",
        )
        db.commit.assert_called_once_with()


class AtomicDocumentClaimTests(unittest.TestCase):
    def test_concurrent_claims_succeed_only_once(self):
        """两个事务同时领取时，只有一个能把 pending 改为 processing。"""

        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "claim.db"
            engine = create_engine(
                f"sqlite:///{db_path}",
                connect_args={
                    "check_same_thread": False,
                    "timeout": 10,
                },
            )
            Base.metadata.create_all(engine)
            session_factory = sessionmaker(
                bind=engine,
                autoflush=False,
                expire_on_commit=False,
            )

            with session_factory() as db:
                db.add(DocumentRecord(
                    document_id="claim-document",
                    filename="claim.txt",
                    file_path=str(Path(temp_dir) / "claim.txt"),
                    file_size=1,
                    file_hash="c" * 64,
                    status="pending",
                ))
                db.commit()

            barrier = Barrier(2)

            def claim():
                with session_factory() as db:
                    barrier.wait(timeout=5)
                    document = DocumentRepository(
                        db
                    ).claim_pending("claim-document")
                    return (
                        document.document_id
                        if document is not None
                        else None
                    )

            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(
                    lambda _: claim(),
                    range(2),
                ))

            self.assertEqual(
                [result for result in results if result],
                ["claim-document"],
            )

            with session_factory() as db:
                document = db.get(
                    DocumentRecord,
                    "claim-document",
                )
                self.assertEqual(
                    document.status,
                    "processing",
                )

            engine.dispose()

    def test_duplicate_background_tasks_process_once(self):
        """重复执行 process_document 时，解析和 FAISS 入库只发生一次。"""

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_path = root / "tasks.db"
            file_path = root / "knowledge.txt"
            file_path.write_text("测试内容", encoding="utf-8")

            engine = create_engine(
                f"sqlite:///{db_path}",
                connect_args={
                    "check_same_thread": False,
                    "timeout": 10,
                },
            )
            Base.metadata.create_all(engine)
            session_factory = sessionmaker(
                bind=engine,
                autoflush=False,
                expire_on_commit=False,
            )

            with session_factory() as db:
                db.add(DocumentRecord(
                    document_id="task-document",
                    filename="knowledge.txt",
                    file_path=str(file_path),
                    file_size=file_path.stat().st_size,
                    file_hash="d" * 64,
                    status="pending",
                ))
                db.commit()

            class CountingPipeline:
                def __init__(self):
                    self.calls = 0
                    self.lock = Lock()

                def process(self, file_path, document_id):
                    with self.lock:
                        self.calls += 1
                    return make_chunks(document_id, 1)

            pipeline = CountingPipeline()
            faiss_service = FAISSService(
                index_dir=root / "index",
                embedding_service=FakeEmbeddingService(),
            )
            ingestion = DocumentIngestionService(
                pipeline=pipeline,
                faiss_service=faiss_service,
                session_factory=session_factory,
            )

            with ThreadPoolExecutor(max_workers=2) as executor:
                list(executor.map(
                    ingestion.process_document,
                    ["task-document", "task-document"],
                ))

            self.assertEqual(pipeline.calls, 1)
            self.assertEqual(faiss_service.index_size, 1)

            with session_factory() as db:
                document = db.get(
                    DocumentRecord,
                    "task-document",
                )
                self.assertEqual(document.status, "indexed")
                self.assertEqual(document.total_chunks, 1)

            engine.dispose()


class FAISSCacheAndConcurrencyTests(unittest.TestCase):
    def test_search_waits_until_ingestion_finishes(self):
        """
        验证：
        1. 上传线程在保存索引期间持有锁
        2. 搜索线程不能在保存尚未完成时执行检索
        3. 上传完成后，搜索能够继续
        4. 磁盘索引包含新增 Chunk
        """

        with tempfile.TemporaryDirectory() as temp_dir:
            index_dir = Path(temp_dir)
    
            service = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
    
            # 先创建一个包含 1 个 Chunk 的索引
            service.build_index(make_chunks("old", 1))
            service.save_index()
    
            # 模拟文档解析，固定返回一个新的 Chunk
            class FakePipeline:
                def process(self, file_path, document_id):
                    return make_chunks("new", 1)
    
            ingestion = DocumentIngestionService(
                pipeline=FakePipeline(),
                faiss_service=service,
            )
    
            # 线程间用来传递信号的对象
            saving_started = Event()
            allow_save = Event()
            search_started = Event()
            search_entered = Event()
    
            # 保留原来的保存方法
            original_save = service.save_index
            original_embed_query = (
                service.embedding_service.embed_query
            )
    
            def slow_save():
                # 告诉主线程：上传线程已进入保存阶段
                saving_started.set()
    
                # 故意停在这里，等待主线程放行
                if not allow_save.wait(timeout=5):
                    raise TimeoutError("等待保存放行超时")
    
                # 放行后才真正保存 FAISS
                return original_save()
    
            def tracked_embed_query(query):
                # 真正执行检索向量化时才设置此信号
                search_entered.set()
                return original_embed_query(query)
    
            def upload_task():
                return ingestion._process_and_index(
                    file_path=Path("dummy.txt"),
                    document_id="new",
                )
    
            def search_task():
                search_started.set()
                return service.search("new 知识片段", k=2)
    
            with (
                patch.object(
                    service,
                    "save_index",
                    side_effect=slow_save,
                ),
                patch.object(
                    service.embedding_service,
                    "embed_query",
                    side_effect=tracked_embed_query,
                ),
                ThreadPoolExecutor(max_workers=2) as executor,
            ):
                upload_future = executor.submit(upload_task)
    
                try:
                    # 等待上传线程进入保存阶段
                    self.assertTrue(
                        saving_started.wait(timeout=5),
                        "上传线程没有进入保存阶段",
                    )
    
                    # 此时上传线程还持有外层 RLock
                    search_future = executor.submit(search_task)
    
                    self.assertTrue(
                        search_started.wait(timeout=5),
                        "搜索线程没有启动",
                    )
    
                    # 给搜索线程一点时间尝试获取锁
                    # 如果锁有效，检索不能进入 embed_query
                    self.assertFalse(
                        search_entered.wait(timeout=0.2),
                        "保存未结束，搜索却进入了检索逻辑",
                    )
    
                    # 搜索此时还不能完成
                    self.assertFalse(search_future.done())
    
                finally:
                    # 无论断言成功或失败，都放行上传线程
                    # 避免测试卡死
                    allow_save.set()
    
                # 等待两个线程真正结束
                self.assertEqual(
                    upload_future.result(timeout=5), 1
                )
    
                results = search_future.result(timeout=5)
                self.assertTrue(results)
    
            # 内存索引最终有 2 个 Chunk
            self.assertEqual(service.index_size, 2)
    
            # 重启式加载：检查磁盘是否也有 2 个 Chunk
            fresh_service = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
            fresh_service.load_index()
    
            self.assertEqual(fresh_service.index_size, 2)

    def test_cache_refreshes_after_another_service_updates_disk(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            index_dir = Path(temp_dir)
            first = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
            first.build_index(make_chunks("first", 1))
            first.save_index()

            second = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
            second.load_index()
            second.add_chunks(make_chunks("second", 1))
            second.save_index()

            self.assertEqual(first.index_size, 1)
            first.load_index()
            self.assertEqual(first.index_size, 2)

    """
    追加chunk时，如果内存中的vector_store已经成功追加了新的chunk但是磁盘追加失败
    为了保证磁盘和内存索引的一致性，需要丢弃当前内存索引，再从磁盘重新加载上一次成功保存的完整索引。
    """

    def test_save_failure_keeps_memory_and_disk_consistent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            index_dir = Path(temp_dir)
    
            service = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
    
            # 1. 建立初始索引：1 个 Chunk
            service.build_index(make_chunks("original", 1))
            service.save_index()
    
            self.assertEqual(service.index_size, 1)
    
            # 2. 创建入库服务
            ingestion = DocumentIngestionService(
                pipeline=DocumentPipeline(),
                faiss_service=service,
            )
    
            # 3. 准备新的 TXT 文档
            new_file = index_dir / "new_document.txt"
            new_file.write_text(
                "这是一个新的知识库文档，用于测试索引保存失败。",
                encoding="utf-8",
            )
    
            # 4. 模拟 save_index 在写磁盘前失败
            with patch.object(
                service,
                "save_index",
                side_effect=OSError("模拟磁盘写入失败"),
            ):
                with self.assertRaises(OSError):
                    ingestion._process_and_index(
                        file_path=new_file,
                        document_id="new_document",
                    )
    
            # 5. 内存索引不应保留未持久化的新 Chunk
            self.assertEqual(
                service.index_size,
                1,
                "保存失败后，内存索引仍然包含新 Chunk",
            )
    
            # 6. 使用新实例从磁盘读取，验证原始数据完整
            fresh_service = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
    
            fresh_service.load_index()
    
            self.assertEqual(fresh_service.index_size, 1)

    def test_concurrent_search_and_add_do_not_corrupt_index(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = FAISSService(
                index_dir=Path(temp_dir),
                embedding_service=FakeEmbeddingService(),
            )
            service.build_index(make_chunks("base", 5))
            service.save_index()

            def search():
                for _ in range(20):
                    results = service.search("base 知识片段", k=3)
                    self.assertTrue(results)

            def add():
                for index in range(5):
                    service.add_chunks(
                        make_chunks(f"extra_{index}", 1)
                    )
                    service.save_index()

            with ThreadPoolExecutor(max_workers=4) as executor:
                futures = [
                    executor.submit(search),
                    executor.submit(search),
                    executor.submit(add),
                ]

                for future in futures:
                    future.result()

            self.assertEqual(service.index_size, 10)
