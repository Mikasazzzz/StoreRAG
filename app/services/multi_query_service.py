"""多查询混合检索：查询生成、多路召回、全局 RRF 和单次重排。"""

import hashlib
import logging
import re
from dataclasses import dataclass, replace

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from app.core.index_lock import faiss_index_lock
from app.services.cache_service import CacheService
from app.services.hybrid_search_service import (
    HybridSearchService,
)
from app.services.query_utils import normalize_query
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
QUERY_LIST_PREFIX = re.compile(
    r"^\s*(?:\d+[\.\)、:]|[-*])\s*"
)
MULTI_QUERY_POLICY_VERSION = "multi-query-rrf-v1"


@dataclass(frozen=True)
class MultiQuerySearchResponse:
    """Multi-Query 最终结果和查询诊断。"""

    results: list[HybridSearchResult]
    queries: list[str]
    index_version: str | None
    dense_k: int
    bm25_k: int
    rrf_k: int
    candidate_limit: int
    top_k: int
    rerank: bool
    cached: bool


class MultiQueryService:
    """使用一个共享 LLM 生成查询，并复用 Hybrid 双路召回。"""

    def __init__(
        self,
        hybrid_search_service: HybridSearchService,
        reranker_service: RerankerService,
        cache_service: CacheService | None,
        llm,
        max_generated_queries: int = 3,
        candidate_limit: int = 20,
        top_k: int = 3,
    ):
        if max_generated_queries < 1:
            raise ValueError("max_generated_queries 必须大于 0")
        if candidate_limit < 1 or top_k < 1:
            raise ValueError("候选数量和 top_k 必须大于 0")

        self.hybrid_search_service = hybrid_search_service
        self.reranker_service = reranker_service
        self.cache_service = cache_service
        self.llm_signature = self._llm_signature(llm)
        self.max_generated_queries = max_generated_queries
        self.candidate_limit = min(candidate_limit, 20)
        self.top_k = top_k
        self.prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "你是企业知识库检索查询生成器。"
                "请根据用户原始问题生成不同表达或不同检索角度的查询。"
                "每行只输出一个查询，不要编号，不要解释。"
                "保留原问题中的实体、数字和技术术语。",
            ),
            (
                "human",
                "请生成最多 {max_queries} 个检索查询。\n"
                "用户原始问题：{question}",
            ),
        ])
        self.chain = (
            self.prompt
            | llm
            | StrOutputParser()
        )

    def generate_queries(self, question: str) -> list[str]:
        """生成并清洗查询，原始问题始终位于第一位。"""

        original = normalize_query(question)
        if not original:
            return []

        queries = [original]
        seen = {original.casefold()}

        try:
            response = self.chain.invoke({
                "question": original,
                "max_queries": self.max_generated_queries,
            })
        except Exception:
            logger.warning(
                "Multi-Query 查询生成失败，回退原始问题",
                exc_info=True,
            )
            return queries

        for line in str(response).splitlines():
            candidate = QUERY_LIST_PREFIX.sub("", line).strip()
            candidate = candidate.strip("\"'“”‘’ ")
            candidate = normalize_query(candidate)
            key = candidate.casefold()

            if not candidate or key in seen:
                continue

            queries.append(candidate)
            seen.add(key)

            if len(queries) - 1 >= self.max_generated_queries:
                break

        return queries

    def search(
        self,
        question: str,
        *,
        dense_k: int = 10,
        bm25_k: int = 10,
        rrf_k: int = 60,
        rerank: bool | None = None,
        top_k: int | None = None,
        scope: RetrievalScope | None = None,
    ) -> MultiQuerySearchResponse:
        """强制 ACL 的多查询检索，不能复用旧的全局缓存。"""

        allowed_ids = require_retrieval_scope(scope)

        original = normalize_query(question)
        if not original:
            raise ValueError("检索问题不能为空")
        effective_top_k = top_k or self.top_k
        if effective_top_k < 1:
            raise ValueError("top_k 必须大于 0")
        effective_rerank = (
            self.hybrid_search_service.rerank_enabled
            if rerank is None
            else rerank
        )

        if not allowed_ids:
            return MultiQuerySearchResponse(
                results=[],
                queries=[original],
                index_version=None,
                dense_k=dense_k,
                bm25_k=bm25_k,
                rrf_k=rrf_k,
                candidate_limit=self.candidate_limit,
                top_k=effective_top_k,
                rerank=effective_rerank,
                cached=False,
            )

        with faiss_index_lock:
            index_version = (
                self.hybrid_search_service.faiss_service
                .get_current_index_version()
            )
            if index_version is None:
                return MultiQuerySearchResponse(
                    results=[],
                    queries=[original],
                    index_version=None,
                    dense_k=dense_k,
                    bm25_k=bm25_k,
                    rrf_k=rrf_k,
                    candidate_limit=self.candidate_limit,
                    top_k=effective_top_k,
                    rerank=effective_rerank,
                    cached=False,
                )

            # ACL 版本未建模，故不能使用旧的跨用户结果缓存。
            # 索引版本只用于一致性检查，不用于缓存命中。

        # LLM 调用期间不持有 FAISS 全局锁。
        queries = self.generate_queries(original)

        with faiss_index_lock:
            snapshot = (
                self.hybrid_search_service.faiss_service
                .get_index_snapshot()
            )
            if snapshot.version is None:
                return MultiQuerySearchResponse(
                    results=[],
                    queries=queries,
                    index_version=None,
                    dense_k=dense_k,
                    bm25_k=bm25_k,
                    rrf_k=rrf_k,
                    candidate_limit=self.candidate_limit,
                    top_k=effective_top_k,
                    rerank=effective_rerank,
                    cached=False,
                )

            # 即使索引版本在查询生成期间变化，也只在最新快照上
            # 执行带 ACL 的新召回；不查询旧 Redis 缓存。

            recall_sets = []
            for query in queries:
                recall_sets.append(
                    self.hybrid_search_service.recall_with_snapshot(
                        query=query,
                        snapshot=snapshot,
                        strategy="hybrid",
                        dense_k=dense_k,
                        bm25_k=bm25_k,
                        rrf_k=rrf_k,
                        scope=scope,
                    ).results
                )

        global_candidates = [
            result
            for result in self._global_rrf(recall_sets, rrf_k)
            if str(
                result.document.metadata.get("document_id") or ""
            ) in allowed_ids
        ][: self.candidate_limit]

        # 只用原始问题执行一次可选 CrossEncoder，且在 FAISS 锁外。
        final_results = self.reranker_service.rerank(
            query=original,
            candidates=global_candidates,
            top_k=effective_top_k,
            enabled=effective_rerank,
        )
        final_results = [
            result for result in final_results
            if str(
                result.document.metadata.get("document_id") or ""
            ) in allowed_ids
        ]
        # 本阶段不存储含文档内容的跨用户 Multi-Query 缓存。

        return self._response(
            results=final_results,
            queries=queries,
            index_version=snapshot.version,
            dense_k=dense_k,
            bm25_k=bm25_k,
            rrf_k=rrf_k,
            rerank=effective_rerank,
            cached=False,
            top_k=effective_top_k,
        )

    @staticmethod
    def _global_rrf(
        recall_sets: list[list[HybridSearchResult]],
        rrf_k: int,
    ) -> list[HybridSearchResult]:
        """对所有查询的局部 RRF 排名执行全局 RRF。"""

        merged = {}
        best_local_score = {}

        for results in recall_sets:
            for rank, result in enumerate(results, start=1):
                key = document_chunk_key(result.document)
                contribution = rrf_contribution(rank, rrf_k)

                if key not in merged:
                    merged[key] = replace(
                        result,
                        rrf_score=contribution,
                        rerank_score=None,
                    )
                    best_local_score[key] = result.rrf_score
                    continue

                current = merged[key]
                current.rrf_score += contribution

                if result.rrf_score > best_local_score[key]:
                    current.dense_score = result.dense_score
                    current.dense_rank = result.dense_rank
                    current.bm25_score = result.bm25_score
                    current.bm25_rank = result.bm25_rank
                    best_local_score[key] = result.rrf_score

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
                document_chunk_key(result.document),
            )
        )
        return results

    def _build_cache_key(
        self,
        question: str,
        index_version: str,
        dense_k: int,
        bm25_k: int,
        rrf_k: int,
        rerank: bool,
        top_k: int,
    ) -> str:
        """生成只用于 Multi-Query 的缓存 Key。"""

        query_hash = hashlib.sha256(
            question.encode("utf-8")
        ).hexdigest()
        reranker_signature = (
            self.reranker_service.cache_signature
            if rerank
            else "rerank_disabled"
        )
        return (
            "rag:multi-query-search:v1:"
            f"{index_version}:"
            f"{query_hash}:"
            f"{dense_k}:"
            f"{bm25_k}:"
            f"{rrf_k}:"
            f"{self.candidate_limit}:"
            f"{top_k}:"
            f"{self.max_generated_queries}:"
            f"{int(rerank)}:"
            f"{reranker_signature}:"
            f"{self.llm_signature}:"
            f"{self.hybrid_search_service.bm25_service.tokenizer_version}:"
            f"{MULTI_QUERY_POLICY_VERSION}"
        )

    @staticmethod
    def _llm_signature(llm) -> str:
        """生成不依赖内存地址的查询生成模型签名。"""

        model_name = getattr(llm, "model_name", None)
        if model_name is None:
            model_name = getattr(llm, "model", None)

        if model_name is None:
            return type(llm).__name__

        digest = hashlib.sha256(
            str(model_name).encode("utf-8")
        ).hexdigest()[:12]
        return f"{type(llm).__name__}:{digest}"

    def _get_cached(
        self,
        cache_key: str,
    ) -> tuple[list[HybridSearchResult], list[str]] | None:
        """读取并还原 Multi-Query 缓存。"""

        if (
            self.cache_service is None
            or self.cache_service.client is None
        ):
            return None

        cached = self.cache_service.get(cache_key)
        if cached is None:
            return None

        return (
            self.hybrid_search_service.deserialize_results(
                cached["results"]
            ),
            list(cached.get("queries", [])),
        )

    def _set_cached(
        self,
        cache_key: str,
        results: list[HybridSearchResult],
        queries: list[str],
    ) -> None:
        """写入 Multi-Query 最终结果和生成的查询。"""

        if (
            self.cache_service is None
            or self.cache_service.client is None
        ):
            return

        self.cache_service.set(
            cache_key,
            {
                "results": (
                    self.hybrid_search_service.serialize_results(
                        results
                    )
                ),
                "queries": queries,
            },
        )

    def _response(
        self,
        *,
        results: list[HybridSearchResult],
        queries: list[str],
        index_version: str | None,
        dense_k: int,
        bm25_k: int,
        rrf_k: int,
        rerank: bool,
        cached: bool,
        top_k: int | None = None,
    ) -> MultiQuerySearchResponse:
        return MultiQuerySearchResponse(
            results=results,
            queries=queries,
            index_version=index_version,
            dense_k=dense_k,
            bm25_k=bm25_k,
            rrf_k=rrf_k,
            candidate_limit=self.candidate_limit,
            top_k=top_k or self.top_k,
            rerank=rerank,
            cached=cached,
        )
