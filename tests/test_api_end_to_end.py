import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.basic_rag import router as basic_rag_router
from app.api.cache import router as cache_router
from app.api.chat import router as chat_router
from app.api.documents import router as documents_router
from app.api.search import router as search_router
from app.db.base import Base
from app.models.document import Document
from app.models.identity import Membership, Organization, User
from app.services.context_service import ContextService
from app.services.cache_service import CacheService
from app.services.conversation_memory_service import (
    ConversationMemoryService,
)
from app.services.bm25_service import BM25Service
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.document_pipeline import DocumentPipeline
from app.services.faiss_service import FAISSService
from app.services.hybrid_search_service import HybridSearchService
from app.services.rag_graph_acl import build_rag_graph
from app.services.rag_service import RAGService
from app.services.reranker_service import RerankerService
from app.security.policies import Role
from tests.fakes import (
    FailingPipeline,
    FakeEmbeddingService,
    TemporaryUploadService,
    install_api_auth,
)


class EndToEndAPITests(unittest.TestCase):

    def test_upload_search_and_chat_use_shared_services(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            upload_dir = root / "uploads"
            upload_dir.mkdir()

            embedding = FakeEmbeddingService()
            faiss_service = FAISSService(
                index_dir=root / "index",
                embedding_service=embedding,
            )
            engine = create_engine(
                "sqlite://",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
            Base.metadata.create_all(engine)
            session_factory = sessionmaker(
                bind=engine,
                autoflush=False,
                expire_on_commit=False,
            )
            with session_factory() as db:
                db.add(Organization(
                    id="org-test",
                    slug="test-org",
                    name="测试组织",
                ))
                db.add(User(
                    id="user-editor",
                    email="editor@example.com",
                    password_hash="not-used",
                ))
                db.add(Membership(
                    user_id="user-editor",
                    organization_id="org-test",
                    role="editor",
                ))
                db.commit()

            ingestion = DocumentIngestionService(
                document_service=TemporaryUploadService(upload_dir),
                pipeline=DocumentPipeline(),
                faiss_service=faiss_service,
                session_factory=session_factory,
            )

            def fake_llm(prompt_value):
                system = prompt_value.to_messages()[0].content
                if "检索质量评估员" in system:
                    return "相关"
                if "证据检查员" in system:
                    return "通过"
                return "KnowFlow 支持文档上传、检索和带来源问答。"

            cache_service = CacheService(redis_url=None)
            conversation_memory = ConversationMemoryService(
                cache_service=cache_service,
                llm=RunnableLambda(fake_llm),
            )
            reranker_service = RerankerService()
            bm25_service = BM25Service()
            hybrid_search_service = HybridSearchService(
                faiss_service=faiss_service,
                bm25_service=bm25_service,
                reranker_service=reranker_service,
                cache_service=cache_service,
                dense_k=5,
                bm25_k=5,
                top_k=3,
                default_strategy="dense",
                rerank_enabled=False,
            )
            rag_service = RAGService(
                context_service=ContextService(
                    hybrid_search_service=hybrid_search_service
                ),
                llm=RunnableLambda(fake_llm),
            )

            app = FastAPI()
            app.state.document_ingestion_service = ingestion
            app.state.faiss_service = faiss_service
            app.state.cache_service = cache_service
            app.state.conversation_memory_service = (
                conversation_memory
            )
            app.state.bm25_service = bm25_service
            app.state.reranker_service = reranker_service
            app.state.hybrid_search_service = hybrid_search_service
            app.state.rag_service = rag_service
            app.state.rag_graph = build_rag_graph(rag_service)
            app.include_router(documents_router)
            app.include_router(search_router)
            app.include_router(chat_router)
            app.include_router(basic_rag_router)
            app.include_router(cache_router)
            install_api_auth(
                app,
                user_id="user-editor",
                role=Role.EDITOR,
                session_factory=session_factory,
            )

            with TestClient(app) as client:
                upload_response = client.post(
                    "/api/v1/documents/upload",
                    files={
                        "file": (
                            "knowledge.txt",
                            BytesIO(
                                "KnowFlow 支持文档上传、向量检索和 RAG 问答。"
                                .encode("utf-8")
                            ),
                            "text/plain",
                        )
                    },
                )

                self.assertEqual(upload_response.status_code, 202)
                self.assertEqual(
                    upload_response.json()["status"],
                    "pending",
                )
                document_id = upload_response.json()["document_id"]

                with session_factory() as db:
                    document = db.get(Document, document_id)
                    self.assertEqual(document.status, "indexed")

                search_response = client.post(
                    "/api/v1/search",
                    json={
                        "query": "KnowFlow 支持什么",
                        "strategy": "hybrid",
                        "dense_k": 5,
                        "bm25_k": 5,
                        "top_k": 3,
                    },
                )

                self.assertEqual(search_response.status_code, 200)
                self.assertGreater(
                    search_response.json()["total_results"],
                    0,
                )
                search_body = search_response.json()
                self.assertEqual(
                    search_body["retrieval"]["strategy"],
                    "hybrid",
                )
                self.assertIn(
                    "bm25_rank",
                    search_body["documents"][0],
                )
                self.assertIn(
                    "rrf_score",
                    search_body["documents"][0],
                )

                chat_response = client.post(
                    "/api/v1/chat",
                    json={
                        "question": "KnowFlow 支持什么？",
                        "strategy": "hybrid",
                        "dense_k": 10,
                        "bm25_k": 10,
                        "top_k": 3,
                        "rrf_k": 60,
                        "rerank": False,
                    },
                )

                self.assertEqual(chat_response.status_code, 200)
                chat_body = chat_response.json()
                self.assertIn("文档上传", chat_body["answer"])
                self.assertGreater(len(chat_body["sources"]), 0)
                self.assertTrue(chat_body["metadata"]["is_relevant"])
                self.assertTrue(chat_body["metadata"]["is_grounded"])
                self.assertEqual(
                    chat_body["metadata"]["rag_type"],
                    "agentic",
                )
                self.assertEqual(
                    chat_body["metadata"]["retrieval"]["strategy"],
                    "hybrid",
                )

                basic_response = client.post(
                    "/api/v1/basic-rag",
                    json={"question": "KnowFlow 支持什么？"},
                )

                self.assertEqual(basic_response.status_code, 200)
                basic_body = basic_response.json()
                self.assertIn(
                    "文档上传",
                    basic_body["answer"],
                )
                self.assertGreater(
                    len(basic_body["sources"]),
                    0,
                )
                self.assertEqual(
                    basic_body["metadata"]["rag_type"],
                    "basic",
                )
                self.assertEqual(
                    basic_body["metadata"][
                        "retrieval_retries"
                    ],
                    0,
                )
                self.assertEqual(
                    basic_body["metadata"]["retrieval"]["strategy"],
                    "dense",
                )

                hybrid_basic_response = client.post(
                    "/api/v1/basic-rag",
                    json={
                        "question": "KnowFlow 支持什么？",
                        "strategy": "hybrid",
                        "dense_k": 5,
                        "bm25_k": 5,
                        "top_k": 2,
                        "rerank": False,
                    },
                )
                self.assertEqual(
                    hybrid_basic_response.status_code,
                    200,
                )
                self.assertEqual(
                    hybrid_basic_response.json()[
                        "metadata"
                    ]["retrieval"]["strategy"],
                    "hybrid",
                )

                cache_response = client.get(
                    "/api/v1/cache/stats"
                )
                self.assertEqual(cache_response.status_code, 200)
                cache_body = cache_response.json()
                self.assertFalse(cache_body["enabled"])
                self.assertEqual(
                    cache_body["source"],
                    "process",
                )
                self.assertIn("hit_rate", cache_body)


class BackgroundIngestionFailureTests(unittest.TestCase):
    def test_failure_marks_document_failed_and_removes_file(self):
        """后台解析失败时写入 failed 状态并清理原始文件。"""

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            engine = create_engine(
                "sqlite://",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
            Base.metadata.create_all(engine)
            session_factory = sessionmaker(
                bind=engine,
                autoflush=False,
                expire_on_commit=False,
            )

            file_path = root / "broken.txt"
            file_path.write_text("无法解析", encoding="utf-8")

            with session_factory() as db:
                db.add(Document(
                    document_id="broken-document",
                    filename="broken.txt",
                    file_path=str(file_path),
                    file_size=file_path.stat().st_size,
                    status="pending",
                    file_hash="b" * 64,
                ))
                db.commit()

            ingestion = DocumentIngestionService(
                pipeline=FailingPipeline(),
                faiss_service=FAISSService(
                    index_dir=root / "index",
                    embedding_service=FakeEmbeddingService(),
                ),
                session_factory=session_factory,
            )
            with self.assertLogs(
                "app.services.document_ingestion_service",
                level="ERROR",
            ):
                ingestion.process_document("broken-document")

            with session_factory() as db:
                document = db.get(Document, "broken-document")
                self.assertEqual(document.status, "failed")
                self.assertIn(
                    "模拟解析失败",
                    document.error_message,
                )

            self.assertFalse(file_path.exists())
