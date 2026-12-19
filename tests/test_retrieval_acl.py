"""Hybrid / FAISS / BM25 的 ACL 边界测试，不依赖 PostgreSQL/Redis/LLM。

运行：
    python -m pytest tests/test_retrieval_acl.py -v

依赖现有项目安装的 langchain-community、langchain-core 和 rank-bm25。
"""

from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from app.services.bm25_service import BM25Service
from app.services.faiss_service import FAISSService, IndexSnapshot
from app.services.hybrid_search_service import HybridSearchService
from app.services.multi_query_service import MultiQueryService
from app.services.retrieval_acl_service import (
    RetrievalAccessDenied,
    RetrievalScope,
)


def chunk(document_id, index=1, content="Redis permission testing"):
    return Document(
        page_content=content,
        metadata={
            "document_id": document_id,
            "chunk_id": f"{document_id}:{index}",
        },
    )


class CacheMustNotBeUsed:
    client = object()

    def get(self, key):
        raise AssertionError("不允许读取旧的跨用户检索缓存")

    def set(self, key, value):
        raise AssertionError("不允许写入跨用户检索缓存")


class FakeFAISS:
    def __init__(self):
        self.docs = [chunk("private"), chunk("shared")]
        self.calls = 0

    def get_current_index_version(self):
        return "test-v1"

    def search_authorized(self, query, k, *, allowed_document_ids):
        self.calls += 1
        return [
            (doc, float(i))
            for i, doc in enumerate(self.docs)
            if doc.metadata["document_id"] in allowed_document_ids
        ][:k]

    def get_index_snapshot(self):
        return IndexSnapshot(
            version="test-v1",
            documents=tuple(self.docs),
        )


class FakeReranker:
    cache_signature = "test"
    mode = "disabled"

    def rerank(self, *, query, candidates, top_k, enabled):
        return candidates[:top_k]


def make_service():
    return HybridSearchService(
        faiss_service=FakeFAISS(),
        bm25_service=None,
        reranker_service=FakeReranker(),
        cache_service=CacheMustNotBeUsed(),
        dense_k=3,
        bm25_k=3,
        top_k=2,
        default_strategy="dense",
        rerank_enabled=False,
    )


def scope(*document_ids):
    return RetrievalScope(
        actor_id="viewer_1",
        organization_id="org_1",
        allowed_document_ids=frozenset(document_ids),
    )


def test_missing_acl_rejected_before_search():
    service = make_service()
    with pytest.raises(RetrievalAccessDenied):
        service.search("Redis permission")


def test_empty_acl_returns_no_content_without_index_access():
    service = make_service()
    response = service.search("Redis permission", scope=scope())
    assert response.results == []
    assert service.faiss_service.calls == 0


def test_dense_search_returns_only_authorized_chunks():
    service = make_service()
    response = service.search(
        "Redis permission",
        strategy="dense",
        scope=scope("shared"),
    )
    assert [
        r.document.metadata["document_id"]
        for r in response.results
    ] == ["shared"]
    assert response.cached is False


def test_hybrid_search_filters_before_rrf_and_rerank():
    service = make_service()
    response = service.search(
        "Redis permission",
        strategy="hybrid",
        scope=scope("shared"),
    )
    assert response.results
    assert {
        r.document.metadata["document_id"]
        for r in response.results
    } == {"shared"}


def test_faiss_fetches_full_candidate_set_before_filter():
    authorized = chunk("shared")
    forbidden = chunk("private")
    calls = []

    class FakeVectorStore:
        index = SimpleNamespace(ntotal=2)

        def similarity_search_with_score_by_vector(
            self, *, embedding, k, filter, fetch_k
        ):
            calls.append((k, fetch_k))
            assert filter(authorized.metadata)
            assert not filter(forbidden.metadata)
            # 模拟向量层返回未授权文档，验证输出层兜底检查。
            return [(forbidden, 0.1), (authorized, 0.2)]

    service = FAISSService.__new__(FAISSService)
    service.vector_store = FakeVectorStore()
    service.embedding_service = SimpleNamespace(
        embed_query=lambda query: [0.1, 0.2]
    )
    service.has_index = lambda: True
    service.load_index = lambda: None

    results = service.search_authorized(
        "Redis",
        1,
        allowed_document_ids=frozenset({"shared"}),
    )
    assert len(results) == 1
    assert results[0][0].metadata["document_id"] == "shared"
    assert calls == [(1, 2)]


def test_bm25_is_scoped_to_authorized_documents():
    service = BM25Service()
    docs = (
        chunk("private", content="tokenpriv tokenpriv"),
        chunk("shared", content="tokenpub tokenpub"),
    )
    snapshot = IndexSnapshot(version="test-v1", documents=docs)
    result = service.search_authorized(
        "tokenpub",
        snapshot,
        2,
        allowed_document_ids=frozenset({"shared"}),
    )
    assert len(result) == 1
    assert result[0].document.metadata["document_id"] == "shared"


def test_multiquery_snapshot_missing_scope_rejected():
    service = make_service()
    snapshot = service.faiss_service.get_index_snapshot()
    with pytest.raises(RetrievalAccessDenied):
        service.recall_with_snapshot(
            "Redis", snapshot=snapshot, strategy="hybrid"
        )



def test_multiquery_without_scope_is_denied():
    multi = MultiQueryService.__new__(MultiQueryService)
    with pytest.raises(RetrievalAccessDenied):
        multi.search("Redis")


def test_multiquery_only_uses_authorized_candidates_and_no_cache():
    hybrid = make_service()
    multi = MultiQueryService.__new__(MultiQueryService)
    multi.hybrid_search_service = hybrid
    multi.reranker_service = FakeReranker()
    multi.cache_service = CacheMustNotBeUsed()
    multi.candidate_limit = 20
    multi.top_k = 3
    multi.max_generated_queries = 2
    multi.generate_queries = lambda original: [original, original + " details"]

    response = multi.search(
        "Redis",
        top_k=2,
        scope=scope("shared"),
    )
    assert response.results
    assert {
        result.document.metadata["document_id"]
        for result in response.results
    } == {"shared"}
    assert response.cached is False
