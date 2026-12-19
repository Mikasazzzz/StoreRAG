
import asyncio
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, patch

from fastapi import HTTPException, UploadFile
from langchain_community.vectorstores import FAISS
from langchain_core.runnables import RunnableLambda

from app.main import app, lifespan
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.document_pipeline import DocumentPipeline
from app.services.document_service import DocumentService
from app.services.capability_service import CapabilityService
from app.services.faiss_service import FAISSService
from tests.fakes import FakeEmbeddingService, TemporaryUploadService
from tests.test_ingestion_and_index import make_chunks


class LifespanReuseTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_lifespan_wires_shared_service_once(self):
        """测试实际 lifespan 依赖装配；替换昂贵的真实模型/LLM 初始化。"""
        embedding = FakeEmbeddingService()
        fake_graph = object()
        fake_rag_service = MagicMock()
        fake_rag_service.llm = RunnableLambda(lambda _: "相关")
        fake_multi_query_service = MagicMock()
        fake_intent_router_service = MagicMock()
        fake_conversation_memory_service = MagicMock()
        fake_cache_service = MagicMock()

        with (
            patch("app.main.EmbeddingService", return_value=embedding) as embedding_ctor,
            patch("app.main.RAGService", return_value=fake_rag_service) as rag_ctor,
            patch("app.main.build_rag_graph", return_value=fake_graph) as graph_builder,
            patch(
                "app.main.CacheService",
                return_value=fake_cache_service,
            ),
            patch(
                "app.main.MultiQueryService",
                return_value=fake_multi_query_service,
            ) as multi_query_ctor,
            patch(
                "app.main.IntentRouterService",
                return_value=fake_intent_router_service,
            ),
            patch(
                "app.main.ConversationMemoryService",
                return_value=fake_conversation_memory_service,
            ),
            # lifespan 启动时会执行数据库恢复任务；此测试只验证服务
            # 装配，不应依赖真实 PostgreSQL 连接与迁移后的 schema。
            patch("app.main.DocumentReconciliationService"),
            patch("app.main.run_in_threadpool"),
        ):
            async with lifespan(app):
                faiss_service = app.state.faiss_service
                ingestion = app.state.document_ingestion_service

                self.assertIs(faiss_service.embedding_service, embedding)
                self.assertIs(
                    faiss_service.cache_service,
                    fake_cache_service,
                )
                self.assertIs(ingestion.faiss_service, faiss_service)
                self.assertIs(
                    app.state.cache_service,
                    fake_cache_service,
                )
                self.assertIs(
                    app.state.hybrid_search_service.faiss_service,
                    faiss_service,
                )
                self.assertIs(
                    app.state.multi_query_service,
                    fake_multi_query_service,
                )
                self.assertIs(
                    app.state.intent_router_service,
                    fake_intent_router_service,
                )
                self.assertIs(
                    app.state.conversation_memory_service,
                    fake_conversation_memory_service,
                )
                self.assertIsInstance(
                    app.state.capability_service,
                    CapabilityService,
                )
                self.assertIsNotNone(
                    app.state.observability_service
                )
                self.assertIsNotNone(
                    app.state.tool_gateway_service
                )
                self.assertIs(
                    multi_query_ctor.call_args.kwargs["llm"],
                    fake_rag_service.llm,
                )
                self.assertIs(
                    app.state.rag_service,
                    fake_rag_service,
                )
                self.assertIs(app.state.rag_graph, fake_graph)

                embedding_ctor.assert_called_once()
                rag_ctor.assert_called_once()
                self.assertEqual(
                    rag_ctor.call_args.kwargs[
                        "llm_callbacks"
                    ],
                    [
                        app.state.observability_service
                        .llm_callback
                    ],
                )
                graph_builder.assert_called_once_with(
                    rag_service=fake_rag_service,
                    multi_query_service=fake_multi_query_service,
                    intent_router_service=fake_intent_router_service,
                    graph_retriever=None,
                    retrieval_router_service=ANY,
                )
                context_service = rag_ctor.call_args.kwargs["context_service"]
                self.assertIs(
                    context_service.hybrid_search_service,
                    app.state.hybrid_search_service,
                )

        self.assertNotIn("faiss_service", app.state._state)
        self.assertNotIn("cache_service", app.state._state)
        self.assertNotIn("rag_service", app.state._state)
        self.assertNotIn("hybrid_search_service", app.state._state)
        self.assertNotIn("multi_query_service", app.state._state)
        self.assertNotIn("intent_router_service", app.state._state)
        self.assertNotIn("conversation_memory_service", app.state._state)
        self.assertNotIn("capability_service", app.state._state)
        self.assertNotIn(
            "observability_service",
            app.state._state,
        )
        self.assertNotIn(
            "tool_gateway_service",
            app.state._state,
        )
        self.assertNotIn("reranker_service", app.state._state)
        self.assertNotIn("rag_graph", app.state._state)
        self.assertNotIn("document_ingestion_service", app.state._state)
        fake_cache_service.close.assert_called_once_with()


class CacheHitTests(unittest.TestCase):
    def test_unchanged_disk_index_uses_memory_then_external_change_reloads(self):
        """缓存命中不读盘；另一个服务保存后第一次 load 才重新读盘。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            embedding = FakeEmbeddingService()
            owner = FAISSService(index_dir=path, embedding_service=embedding)
            owner.build_index(make_chunks("one", 1))
            owner.save_index()

            reader = FAISSService(
                index_dir=path,
                embedding_service=FakeEmbeddingService(),
            )
            original_load = FAISS.load_local
            with patch(
                "app.services.faiss_service.FAISS.load_local",
                wraps=original_load,
            ) as disk_load:
                reader.load_index()
                self.assertEqual(disk_load.call_count, 1)
                original_store = reader.vector_store

                reader.load_index()
                reader.load_index()
                self.assertEqual(disk_load.call_count, 1)
                self.assertIs(reader.vector_store, original_store)

                owner.add_chunks(make_chunks("two", 1))
                owner.save_index()

                reader.load_index()
                self.assertEqual(disk_load.call_count, 2)
                self.assertIsNot(reader.vector_store, original_store)
                self.assertEqual(reader.index_size, 2)

                reader.load_index()
                self.assertEqual(disk_load.call_count, 2)


class DocumentServiceUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_upload_and_cleanup_empty_file(self):
        """上传写盘在线程池执行，空文件错误时不会留下临时文件。"""

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            settings = SimpleNamespace(
                UPLOAD_DIR=str(root),
                MAX_UPLOAD_SIZE_MB=1,
            )

            with patch(
                "app.services.document_service.get_settings",
                return_value=settings,
            ):
                service = DocumentService()
                result = await service.save_upload(
                    UploadFile(
                        filename="valid.txt",
                        file=BytesIO("有效内容".encode("utf-8")),
                    )
                )

                self.assertEqual(
                    Path(result["path"]).read_text(encoding="utf-8"),
                    "有效内容",
                )

                with self.assertRaises(HTTPException) as context:
                    await service.save_upload(
                        UploadFile(
                            filename="empty.txt",
                            file=BytesIO(b""),
                        )
                    )

                self.assertEqual(
                    context.exception.status_code,
                    400,
                )
                self.assertEqual(
                    len(list(root.iterdir())),
                    1,
                )


class ConcurrentUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_simultaneous_uploads_persist_every_chunk(self):
        """同一 ingestion/FAISS 实例并发上传后，重启加载不丢数据。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            upload_dir = root / "uploads"
            upload_dir.mkdir()

            embedding = FakeEmbeddingService()
            service = FAISSService(
                index_dir=root / "index",
                embedding_service=embedding,
            )
            ingestion = DocumentIngestionService(
                document_service=TemporaryUploadService(upload_dir),
                pipeline=DocumentPipeline(),
                faiss_service=service,
            )

            async def upload_one(i):
                file = UploadFile(
                    filename=f"test_{i}.txt",
                    file=BytesIO(
                        f"KnowFlow concurrent document unique_{i}".encode("utf-8")
                    ),
                )
                return await ingestion.ingest(file)

            count = 8
            results = await asyncio.gather(
                *(upload_one(i) for i in range(count))
            )

            self.assertEqual(len(results), count)
            self.assertTrue(all(x["status"] == "indexed" for x in results))
            self.assertEqual(len({x["document_id"] for x in results}), count)
            expected_chunks = sum(x["total_chunks"] for x in results)
            self.assertEqual(service.index_size, expected_chunks)
            self.assertEqual(embedding.document_calls, expected_chunks)

            fresh_service = FAISSService(
                index_dir=root / "index",
                embedding_service=FakeEmbeddingService(),
            )
            fresh_service.load_index()
            self.assertEqual(fresh_service.index_size, expected_chunks)

            stored_ids = {
                doc.metadata["document_id"]
                for doc in fresh_service.vector_store.docstore._dict.values()
            }
            self.assertEqual(
                stored_ids,
                {x["document_id"] for x in results},
            )


if __name__ == "__main__":
    unittest.main()
