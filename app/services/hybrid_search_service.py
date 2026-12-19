"""FAISS + BM25 双路召回、RRF 融合和可选 CrossEncoder 重排。"""


import hashlib
import logging
from dataclasses import dataclass
from threading import Lock
from typing import Literal

from langchain_core.documents import Document

from app.core.index_lock import faiss_index_lock
from app.services.bm25_service import (
    BM25Result,
    BM25Service,
)
from app.services.cache_service import CacheService
from app.services.faiss_service import FAISSService, IndexSnapshot
from app.services.query_utils import (
    TOKENIZER_VERSION,
    normalize_query,
)
from app.services.reranker_service import RerankerService
from app.services.retrieval_models import (
    HybridSearchResult,
    document_chunk_key,
)
from app.services.rrf_utils import rrf_contribution
from app.services.retrieval_acl_service import (
    RetrievalScope,
    require_retrieval_scope,
)


logger = logging.getLogger(__name__)
SearchStrategy = Literal["dense", "bm25", "hybrid"]
RETRIEVAL_POLICY_VERSION = "selected-retrieval-v2"


@dataclass(frozen=True)
class HybridSearchResponse:
    """一次混合检索的最终结果和生效参数。"""

    results: list[HybridSearchResult]
    index_version: str | None
    strategy: str
    dense_k: int
    bm25_k: int
    top_k: int
    rrf_k: int
    rerank: bool
    cached: bool


@dataclass(frozen=True)
class HybridRecallResponse:
    """单查询双路召回后的完整 RRF 候选，不执行最终重排。"""

    results: list[HybridSearchResult]
    index_version: str | None


class HybridSearchService:
    """编排 Dense、BM25、RRF 和可选重排。"""

    def __init__(
        self,
        faiss_service: FAISSService,
        bm25_service: BM25Service | None,
        reranker_service: RerankerService,
        cache_service: CacheService | None,
        dense_k: int = 10,
        bm25_k: int = 10,
        top_k: int = 3,
        rrf_k: int = 60, # 控制排名权重差异的平滑常数。越小，排名靠前的结果优势越明显。
        default_strategy: str = "dense",
        rerank_enabled: bool = False,
    ):
        if min(dense_k, bm25_k, top_k, rrf_k) < 1:
            raise ValueError("检索 Top-K 和 RRF 参数必须大于 0")
        if default_strategy not in ("dense", "hybrid"):
            raise ValueError(
                "default_strategy 只支持 dense 或 hybrid"
            )

        self.faiss_service = faiss_service
        self._bm25_service = bm25_service
        self._bm25_lock = Lock()
        self.reranker_service = reranker_service
        self.cache_service = cache_service
        self.dense_k = dense_k
        self.bm25_k = bm25_k
        self.top_k = top_k
        self.rrf_k = rrf_k
        self.default_strategy = default_strategy
        self.rerank_enabled = rerank_enabled

    @property
    def bm25_service(self) -> BM25Service:
        """仅在第一次 Hybrid/BM25 检索时创建 BM25 服务。"""

        if self._bm25_service is None:
            with self._bm25_lock:
                if self._bm25_service is None:
                    self._bm25_service = BM25Service()
        return self._bm25_service

    def search(
        self,
        query: str,
        strategy: SearchStrategy | None = None,
        dense_k: int | None = None,
        bm25_k: int | None = None,
        top_k: int | None = None,
        rerank: bool | None = None,
        rrf_k: int | None = None,
        *,
        scope: RetrievalScope | None = None,
    ) -> HybridSearchResponse:
        """使用服务端 PostgreSQL ACL 限定 Dense、BM25、Hybrid 结果。"""

        allowed_ids = require_retrieval_scope(scope)

        effective_strategy = (
            self.default_strategy
            if strategy is None
            else strategy
        )
        if effective_strategy not in ("dense", "bm25", "hybrid"):
            raise ValueError(
                "strategy 必须是 dense、bm25 或 hybrid"
            )

        effective_rerank = (
            self.rerank_enabled
            if rerank is None
            else rerank
        )

        normalized_query = normalize_query(query)
        if not normalized_query:
            raise ValueError("检索问题不能为空")

        effective_top_k = top_k or self.top_k
        if effective_top_k < 1:
            raise ValueError("检索 Top-K 和 RRF 参数必须大于 0")
        requested_dense_k = dense_k or self.dense_k
        requested_bm25_k = bm25_k or self.bm25_k
        requested_rrf_k = rrf_k or self.rrf_k

        if effective_strategy == "dense":
            effective_dense_k = (
                max(effective_top_k, requested_dense_k)
                if effective_rerank
                else effective_top_k
            )
            effective_bm25_k = 0
            effective_rrf_k = 0
        elif effective_strategy == "bm25":
            effective_dense_k = 0
            effective_bm25_k = (
                max(effective_top_k, requested_bm25_k)
                if effective_rerank
                else effective_top_k
            )
            effective_rrf_k = 0
        else:
            effective_dense_k = max(
                effective_top_k,
                requested_dense_k,
            )
            effective_bm25_k = max(
                effective_top_k,
                requested_bm25_k,
            )
            effective_rrf_k = requested_rrf_k

        if not allowed_ids:
            return HybridSearchResponse(
                results=[],
                index_version=None,
                strategy=effective_strategy,
                dense_k=effective_dense_k,
                bm25_k=effective_bm25_k,
                top_k=effective_top_k,
                rrf_k=effective_rrf_k,
                rerank=effective_rerank,
                cached=False,
            )

        with faiss_index_lock:
            version = (
                self.faiss_service.get_current_index_version()
            )

            if version is None:
                return HybridSearchResponse(
                    results=[],
                    index_version=version,
                    strategy=effective_strategy,
                    dense_k=effective_dense_k,
                    bm25_k=effective_bm25_k,
                    top_k=effective_top_k,
                    rrf_k=effective_rrf_k,
                    rerank=effective_rerank,
                    cached=False,
                )

            # 权限随时可能变化。ACL 结果尚无版本号，
            # 不能读写旧的跨用户 Redis 检索结果缓存。

            snapshot = None
            if (
                effective_strategy in ("bm25", "hybrid")
                and self.bm25_service.index_version != version
            ):
                snapshot = self.faiss_service.get_index_snapshot()
                if snapshot.version != version:
                    raise RuntimeError(
                        "FAISS 版本在混合检索过程中发生变化"
                    )
                if not snapshot.documents:
                    return HybridSearchResponse(
                        results=[],
                        index_version=version,
                        strategy=effective_strategy,
                        dense_k=effective_dense_k,
                        bm25_k=effective_bm25_k,
                        top_k=effective_top_k,
                        rrf_k=effective_rrf_k,
                        rerank=effective_rerank,
                        cached=False,
                    )

            dense_results = (
                self.faiss_service.search_authorized(
                    normalized_query,
                    effective_dense_k,
                    allowed_document_ids=allowed_ids,
                )
                if effective_strategy in ("dense", "hybrid")
                else []
            )
            bm25_results = (
                self.bm25_service.search_authorized(
                    normalized_query,
                    snapshot,
                    effective_bm25_k,
                    allowed_document_ids=allowed_ids,
                )
                if effective_strategy in ("bm25", "hybrid")
                else []
            )
            if effective_strategy == "dense":
                candidates = self._dense_candidates(dense_results)
            elif effective_strategy == "bm25":
                candidates = self._bm25_candidates(bm25_results)
            else:
                candidates = self._rrf_fuse(
                    dense_results=dense_results,
                    bm25_results=bm25_results,
                    rrf_k=effective_rrf_k,
                )

        # RRF 和 CrossEncoder 只处理已授权候选。
        candidates = self._filter_allowed(candidates, allowed_ids)

        final_results = (
            self.reranker_service.rerank(
                query=normalized_query,
                candidates=candidates,
                top_k=effective_top_k,
                enabled=True,
            )
            if effective_rerank
            else candidates[:effective_top_k]
        )

        final_results = self._filter_allowed(
            final_results,
            allowed_ids,
        )

        return HybridSearchResponse(
            results=final_results,
            index_version=version,
            strategy=effective_strategy,
            dense_k=effective_dense_k,
            bm25_k=effective_bm25_k,
            top_k=effective_top_k,
            rrf_k=effective_rrf_k,
            rerank=effective_rerank,
            cached=False,
        )

    def recall_with_snapshot(
        self,
        query: str,
        snapshot: IndexSnapshot,
        *,
        strategy: SearchStrategy = "hybrid",
        dense_k: int = 10,
        bm25_k: int = 10,
        rrf_k: int = 60,
        scope: RetrievalScope | None = None,
    ) -> HybridRecallResponse:
        """按可信文档范围进行单查询双路召回，不使用结果缓存。"""

        allowed_ids = require_retrieval_scope(scope)
        if not allowed_ids:
            return HybridRecallResponse(
                results=[],
                index_version=None,
            )

        if strategy not in ("dense", "bm25", "hybrid"):
            raise ValueError("strategy 必须是 dense、bm25 或 hybrid")
        if min(dense_k, bm25_k, rrf_k) < 1:
            raise ValueError("召回数量和 RRF 参数必须大于 0")

        normalized_query = normalize_query(query)
        if not normalized_query:
            raise ValueError("检索问题不能为空")

        if snapshot.version is None or not snapshot.documents:
            return HybridRecallResponse(
                results=[],
                index_version=snapshot.version,
            )

        with faiss_index_lock:
            current_version = (
                self.faiss_service.get_current_index_version()
            )
            if current_version != snapshot.version:
                raise RuntimeError(
                    "FAISS 索引版本与召回快照不一致"
                )

            dense_results = (
                self.faiss_service.search_authorized(
                    normalized_query,
                    dense_k,
                    allowed_document_ids=allowed_ids,
                )
                if strategy in ("dense", "hybrid")
                else []
            )
            bm25_results = (
                self.bm25_service.search_authorized(
                    normalized_query,
                    snapshot,
                    bm25_k,
                    allowed_document_ids=allowed_ids,
                )
                if strategy in ("bm25", "hybrid")
                else []
            )
            if strategy == "dense":
                fused = self._dense_candidates(dense_results)
            elif strategy == "bm25":
                fused = self._bm25_candidates(bm25_results)
            else:
                fused = self._rrf_fuse(
                    dense_results=dense_results,
                    bm25_results=bm25_results,
                    rrf_k=rrf_k,
                )

        return HybridRecallResponse(
            results=self._filter_allowed(
                fused, allowed_ids
            ),
            index_version=snapshot.version,
        )

    @staticmethod
    def _filter_allowed(
        results: list[HybridSearchResult],
        allowed_ids: frozenset[str],
    ) -> list[HybridSearchResult]:
        """输出层再次检查每条 Chunk 的 document_id，默认拒绝缺失 ID。"""

        return [
            result for result in results
            if str(
                result.document.metadata.get("document_id") or ""
            ) in allowed_ids
        ]

    @staticmethod
    def _document_key(document: Document) -> str:
        """优先使用 chunk_id 合并；缺失时使用内容哈希兜底。"""

        return document_chunk_key(document)

    @staticmethod
    def _dense_candidates(
        dense_results: list[tuple[Document, float]],
    ) -> list[HybridSearchResult]:
        """把 FAISS 原始结果转换为统一候选，不执行 RRF。"""

        return [
            HybridSearchResult(
                document=document,
                dense_score=float(score),
                dense_rank=rank,
                rrf_score=0.0,
            )
            for rank, (document, score) in enumerate(
                dense_results,
                start=1,
            )
        ]

    @staticmethod
    def _bm25_candidates(
        bm25_results: list[BM25Result],
    ) -> list[HybridSearchResult]:
        """把 BM25 原始结果转换为统一候选，不执行 RRF。"""

        return [
            HybridSearchResult(
                document=result.document,
                bm25_score=float(result.score),
                bm25_rank=result.rank,
                rrf_score=0.0,
            )
            for result in bm25_results
        ]

    def _rrf_fuse(
        self,
        *,
        dense_results: list[tuple[Document, float]],
        bm25_results: list[BM25Result],
        rrf_k: int,
    ) -> list[HybridSearchResult]:
        """按 chunk_id 合并双路结果并累加 RRF。"""

        merged: dict[str, HybridSearchResult] = {}

        for rank, (document, score) in enumerate(
            dense_results,
            start=1,
        ):
            key = self._document_key(document)
            result = merged.setdefault(
                key,
                HybridSearchResult(document=document),
            )
            result.dense_score = float(score)
            result.dense_rank = rank
            result.rrf_score += rrf_contribution(rank, rrf_k)

        for bm25_result in bm25_results:
            document = bm25_result.document
            key = self._document_key(document)
            result = merged.setdefault(
                key,
                HybridSearchResult(document=document),
            )
            result.bm25_score = float(bm25_result.score)
            result.bm25_rank = bm25_result.rank
            result.rrf_score += rrf_contribution(
                bm25_result.rank,
                rrf_k,
            )

        results = list(merged.values())
        results.sort(
            key=lambda result: (
                -result.rrf_score,
                result.dense_rank
                if result.dense_rank is not None
                else float("inf"),
                result.bm25_rank
                if result.bm25_rank is not None
                else float("inf"),
                self._document_key(result.document),
            )
        )
        return results

    def _build_cache_key(
        self,
        *,
        query: str,
        version: str,
        strategy: str,
        dense_k: int,
        bm25_k: int,
        top_k: int,
        rrf_k: int,
        rerank: bool,
    ) -> str:
        """生成与索引、召回参数和重排配置一致的缓存 Key。"""

        query_hash = hashlib.sha256(
            query.encode("utf-8")
        ).hexdigest()
        reranker_signature = (
            self.reranker_service.cache_signature
            if rerank
            else "rerank_disabled"
        )

        return (
            "rag:selected-retrieval:v1:"
            f"{version}:"
            f"{query_hash}:"
            f"{strategy}:"
            f"{dense_k}:"
            f"{bm25_k}:"
            f"{top_k}:"
            f"{rrf_k}:"
            f"{int(rerank)}:"
            f"{reranker_signature}:"
            f"{TOKENIZER_VERSION}:"
            f"{RETRIEVAL_POLICY_VERSION}"
        )

    @staticmethod
    def _serialize_results(
        results: list[HybridSearchResult],
    ) -> list[dict]:
        """序列化最终混合检索结果。"""

        return [
            {
                "page_content": result.document.page_content,
                "metadata": result.document.metadata,
                "dense_score": result.dense_score,
                "dense_rank": result.dense_rank,
                "bm25_score": result.bm25_score,
                "bm25_rank": result.bm25_rank,
                "rrf_score": result.rrf_score,
                "rerank_score": result.rerank_score,
            }
            for result in results
        ]

    def serialize_results(
        self,
        results: list[HybridSearchResult],
    ) -> list[dict]:
        """供 Multi-Query 等编排服务复用结果序列化。"""

        return self._serialize_results(results)

    @staticmethod
    def _deserialize_results(
        cached_results: list[dict],
    ) -> list[HybridSearchResult]:
        """反序列化 Redis 中的混合检索结果。"""

        return [
            HybridSearchResult(
                document=Document(
                    page_content=item["page_content"],
                    metadata=item.get("metadata", {}),
                ),
                dense_score=item.get("dense_score"),
                dense_rank=item.get("dense_rank"),
                bm25_score=item.get("bm25_score"),
                bm25_rank=item.get("bm25_rank"),
                rrf_score=float(item["rrf_score"]),
                rerank_score=item.get("rerank_score"),
            )
            for item in cached_results
        ]

    def deserialize_results(
        self,
        cached_results: list[dict],
    ) -> list[HybridSearchResult]:
        """供 Multi-Query 等编排服务复用结果反序列化。"""

        return self._deserialize_results(cached_results)
