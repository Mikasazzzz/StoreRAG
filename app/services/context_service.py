"""把混合检索结果整理为 RAG 上下文和来源引用。"""

from app.services.hybrid_search_service import (
    HybridSearchResponse,
    HybridSearchService,
)

from app.services.retrieval_acl_service import (
    RetrievalScope,
    require_retrieval_scope,
)


class ContextService:
    """Basic RAG 和 Agentic RAG 共用的上下文构建服务。"""

    def __init__(
        self,
        hybrid_search_service: HybridSearchService,
    ):
        self.hybrid_search_service = hybrid_search_service

    def build_context_with_sources_detailed(
        self,
        query: str,
        *,
        strategy: str | None = None,
        dense_k: int = 10,
        bm25_k: int = 10,
        top_k: int = 3,
        rrf_k: int = 60,
        rerank: bool | None = None,
        scope: RetrievalScope | None = None,
    ) -> tuple[str, list[dict], HybridSearchResponse]:
        """必须传入可信授权范围，才能检索与构建 RAG 上下文。"""

        require_retrieval_scope(scope)

        retrieval = self.hybrid_search_service.search(
            query=query,
            strategy=strategy,
            dense_k=dense_k,
            bm25_k=bm25_k,
            top_k=top_k,
            rrf_k=rrf_k,
            rerank=rerank,
            scope=scope,
        )
        context, sources = self.build_context_from_results(
            retrieval.results,
            scope=scope,
        )
        return context, sources, retrieval

    def build_context_from_results(
        self,
        results,
        *,
        scope: RetrievalScope | None = None,
    ) -> tuple[str, list[dict]]:
        """在格式化给 LLM 之前再校验每个 Chunk 的授权文档 ID。"""

        allowed_ids = require_retrieval_scope(scope)

        # 此处选择拒绝整次操作，而不是悄悄删掉某个意外进入的
        # 非授权 Chunk，确保管道上的权限过滤失效能被及时发现。
        for result in results:
            metadata = result.document.metadata
            document_id = str(metadata.get("document_id") or "")
            if document_id not in allowed_ids:
                raise PermissionError("检索结果包含未授权或无归属的 Chunk")

        context_parts = []
        sources = []

        for index, result in enumerate(
            results,
            start=1,
        ):
            document = result.document
            metadata = document.metadata
            context_parts.append(
                f"[资料 {index}]\n"
                f"来源：{metadata.get('source')}\n"
                f"页码：{metadata.get('page_number')}\n"
                f"内容：{document.page_content}"
            )
            sources.append({
                "document_id": metadata.get("document_id"),
                "chunk_id": metadata.get("chunk_id"),
                "source": metadata.get("source"),
                "page_number": metadata.get("page_number"),
                "dense_score": result.dense_score,
                "dense_rank": result.dense_rank,
                "bm25_score": result.bm25_score,
                "bm25_rank": result.bm25_rank,
                "rrf_score": result.rrf_score,
                "rerank_score": result.rerank_score,
            })

        return "\n\n".join(context_parts), sources

    def build_context_with_sources(
        self,
        query: str,
        top_k: int = 3,
        strategy: str | None = None,
        dense_k: int = 10,
        bm25_k: int = 10,
        rrf_k: int = 60,
        rerank: bool | None = None,
        scope: RetrievalScope | None = None,
    ) -> tuple[str, list[dict]]:
        """带 ACL 的二元返回兼容接口。"""

        context, sources, _ = (
            self.build_context_with_sources_detailed(
                query=query,
                strategy=strategy,
                dense_k=dense_k,
                bm25_k=bm25_k,
                top_k=top_k,
                rrf_k=rrf_k,
                rerank=rerank,
                scope=scope,
            )
        )
        return context, sources

    def build_context(
        self,
        query: str,
        top_k: int = 3,
        strategy: str | None = None,
        dense_k: int = 10,
        bm25_k: int = 10,
        rrf_k: int = 60,
        rerank: bool | None = None,
        scope: RetrievalScope | None = None,
    ) -> str:
        """带 ACL 的只返回上下文接口。"""

        context, _ = self.build_context_with_sources(
            query=query,
            top_k=top_k,
            strategy=strategy,
            dense_k=dense_k,
            bm25_k=bm25_k,
            rrf_k=rrf_k,
            rerank=rerank,
            scope=scope,
        )
        return context
