"""检索策略与 Reranker 开关的 pytest 验收测试。"""

from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from pydantic import ValidationError

from app.core.config import Settings
from app.api.search import router as search_router
from app.services.bm25_service import BM25Result
from app.services.faiss_service import IndexSnapshot
from app.services.hybrid_search_service import HybridSearchService
from app.services.reranker_service import (
    RerankerService,
    RerankerUnavailableError,
)
from app.security.dependencies import get_current_principal
from app.security.policies import Principal, Role
from tests.fakes import make_scope


SEARCH_SCOPE = make_scope(
    *(f"doc-dense-{index}" for index in range(10)),
    *(f"doc-bm25-{index}" for index in range(1, 10)),
)


def make_document(chunk_id: str) -> Document:
    return Document(
        page_content=f"content-{chunk_id}",
        metadata={
            "chunk_id": chunk_id,
            "document_id": f"doc-{chunk_id}",
            "corpus_id": f"corpus-{chunk_id}",
            "source": f"{chunk_id}.txt",
        },
    )


class FakeFAISS:
    def __init__(self):
        self.index_version = "index-v1"
        self.documents = tuple(
            make_document(f"dense-{index}")
            for index in range(10)
        )
        self.search_calls = []

    def get_current_index_version(self):
        return self.index_version

    def get_index_snapshot(self):
        return IndexSnapshot(
            self.index_version,
            self.documents,
        )

    def search(self, query, k):
        self.search_calls.append((query, k))
        return [
            (document, float(index))
            for index, document in enumerate(
                self.documents[:k],
                start=1,
            )
        ]

    def search_authorized(
        self,
        query,
        k,
        *,
        allowed_document_ids,
    ):
        self.search_calls.append((query, k))
        candidates = [
            (document, float(index))
            for index, document in enumerate(
                self.documents[:k],
                start=1,
            )
        ]
        return [
            (document, score)
            for document, score in candidates
            if str(
                document.metadata.get("document_id") or ""
            ) in allowed_document_ids
        ]


class FakeBM25:
    tokenizer_version = "fake-tokenizer-v1"
    index_version = "index-v1"

    def __init__(self):
        self.search_calls = []

    def search(self, query, snapshot, k):
        self.search_calls.append((query, snapshot, k))
        return [
            BM25Result(
                document=make_document(f"bm25-{index}"),
                score=float(10 - index),
                rank=index,
            )
            for index in range(1, k + 1)
        ]

    def search_authorized(
        self,
        query,
        snapshot,
        k,
        *,
        allowed_document_ids,
    ):
        self.search_calls.append((query, snapshot, k))
        candidates = [
            BM25Result(
                document=make_document(f"bm25-{index}"),
                score=float(10 - index),
                rank=index,
            )
            for index in range(1, k + 1)
        ]
        return [
            item
            for item in candidates
            if str(
                item.document.metadata.get("document_id") or ""
            ) in allowed_document_ids
        ]


class FakeReranker:
    cache_signature = "fake-cross-encoder"

    def __init__(self):
        self.calls = []

    def rerank(
        self,
        query,
        candidates,
        top_k,
        enabled=True,
    ):
        self.calls.append({
            "query": query,
            "candidate_count": len(candidates),
            "top_k": top_k,
            "enabled": enabled,
        })
        for candidate in candidates:
            candidate.rerank_score = 1.0
        return list(reversed(candidates))[:top_k]


def build_service(
    *,
    default_strategy="dense",
    rerank_enabled=False,
    reranker=None,
    bm25=None,
):
    faiss = FakeFAISS()
    bm25 = bm25 or FakeBM25()
    reranker = reranker or FakeReranker()
    service = HybridSearchService(
        faiss_service=faiss,
        bm25_service=bm25,
        reranker_service=reranker,
        cache_service=None,
        dense_k=5,
        bm25_k=5,
        top_k=2,
        rrf_k=60,
        default_strategy=default_strategy,
        rerank_enabled=rerank_enabled,
    )
    return service, faiss, bm25, reranker


def test_default_settings_are_dense_without_rerank(monkeypatch):
    monkeypatch.delenv("RETRIEVAL_STRATEGY", raising=False)
    monkeypatch.delenv("RERANK_ENABLED", raising=False)

    settings = Settings(_env_file=None)

    assert settings.RETRIEVAL_STRATEGY == "dense"
    assert settings.RERANK_ENABLED is False


def test_invalid_configured_strategy_is_rejected():
    with pytest.raises(ValidationError, match="dense 或 hybrid"):
        Settings(
            _env_file=None,
            RETRIEVAL_STRATEGY="bm25",
        )


def test_dense_mode_uses_only_faiss_without_rrf(
    monkeypatch,
):
    service, faiss, bm25, reranker = build_service()

    def unexpected_rrf(**_kwargs):
        raise AssertionError("Dense 模式不能调用 RRF")

    monkeypatch.setattr(service, "_rrf_fuse", unexpected_rrf)

    response = service.search("测试问题", scope=SEARCH_SCOPE)

    assert response.strategy == "dense"
    assert response.rerank is False
    assert faiss.search_calls == [("测试问题", 2)]
    assert bm25.search_calls == []
    assert reranker.calls == []
    assert len(response.results) == 2
    assert response.results[0].document.metadata["chunk_id"]
    assert response.results[0].document.metadata["corpus_id"]


def test_dense_mode_does_not_initialize_bm25():
    service = HybridSearchService(
        faiss_service=FakeFAISS(),
        bm25_service=None,
        reranker_service=FakeReranker(),
        cache_service=None,
        default_strategy="dense",
        rerank_enabled=False,
        top_k=2,
    )

    service.search("测试问题", scope=SEARCH_SCOPE)

    assert service._bm25_service is None


def test_hybrid_mode_uses_existing_dense_bm25_and_rrf():
    service, faiss, bm25, reranker = build_service(
        default_strategy="hybrid",
    )

    response = service.search("测试问题", scope=SEARCH_SCOPE)

    assert response.strategy == "hybrid"
    assert len(faiss.search_calls) == 1
    assert len(bm25.search_calls) == 1
    assert reranker.calls == []
    assert all(result.rrf_score > 0 for result in response.results)


def test_dense_plus_rerank_uses_candidates_then_reranker():
    reranker = FakeReranker()
    service, faiss, _, _ = build_service(
        reranker=reranker,
    )

    response = service.search(
        "测试问题",
        rerank=True,
        scope=SEARCH_SCOPE,
    )

    assert faiss.search_calls == [("测试问题", 5)]
    assert reranker.calls == [{
        "query": "测试问题",
        "candidate_count": 5,
        "top_k": 2,
        "enabled": True,
    }]
    assert len(response.results) == 2
    assert all(
        result.rerank_score is not None
        for result in response.results
    )


def test_hybrid_plus_rerank_uses_same_reranker():
    service, _, bm25, reranker = build_service(
        default_strategy="hybrid",
        reranker=FakeReranker(),
    )

    response = service.search(
        "测试问题",
        rerank=True,
        scope=SEARCH_SCOPE,
    )

    assert len(bm25.search_calls) == 1
    assert len(reranker.calls) == 1
    assert len(response.results) <= 2
    assert all(
        result.document.metadata["chunk_id"]
        for result in response.results
    )


def test_cache_keys_distinguish_strategy_and_rerank():
    service, _, _, _ = build_service()
    base = {
        "query": "测试问题",
        "version": "index-v1",
        "dense_k": 5,
        "bm25_k": 5,
        "top_k": 2,
        "rrf_k": 60,
    }

    keys = {
        service._build_cache_key(
            **base,
            strategy="dense",
            rerank=False,
        ),
        service._build_cache_key(
            **base,
            strategy="dense",
            rerank=True,
        ),
        service._build_cache_key(
            **base,
            strategy="hybrid",
            rerank=False,
        ),
        service._build_cache_key(
            **base,
            strategy="hybrid",
            rerank=True,
        ),
    }

    assert len(keys) == 4


def test_invalid_runtime_strategy_has_clear_error():
    service, _, _, _ = build_service()

    with pytest.raises(ValueError, match="dense、bm25 或 hybrid"):
        service.search(
            "测试问题",
            strategy="invalid",
            scope=SEARCH_SCOPE,
        )


def test_enabled_reranker_without_model_has_clear_error():
    with pytest.raises(
        RerankerUnavailableError,
        match="RERANKER_MODEL_PATH",
    ):
        RerankerService(enabled=True)


def test_enabled_reranker_with_missing_local_model_has_clear_error():
    with pytest.raises(
        RerankerUnavailableError,
        match="不会自动下载",
    ):
        RerankerService(
            enabled=True,
            model_path="models/not-installed-reranker",
        )


def test_search_api_returns_503_when_reranker_is_unavailable(
    monkeypatch,
):
    service, _, _, _ = build_service(
        reranker=RerankerService(enabled=False),
    )
    app = FastAPI()
    app.state.hybrid_search_service = service
    app.include_router(search_router)
    app.dependency_overrides[get_current_principal] = (
        lambda: Principal(
            user_id="test-user",
            organization_id="org-test",
            role=Role.VIEWER,
        )
    )
    monkeypatch.setattr(
        "app.api.search.build_retrieval_scope",
        lambda _db, _principal: SEARCH_SCOPE,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/search",
            json={
                "query": "测试问题",
                "strategy": "dense",
                "rerank": True,
            },
        )

    assert response.status_code == 503
    assert "CrossEncoder" in response.json()["detail"]
