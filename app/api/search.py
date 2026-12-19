"""双路混合检索 API。"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.security.dependencies import get_current_principal
from app.security.policies import Principal
from app.services.retrieval_acl_service import (
    RetrievalScope,
    RetrievalAccessDenied,
    build_retrieval_scope,
)

from app.dependencies import get_hybrid_search_service
from app.schemas.search import SearchRequest
from app.services.hybrid_search_service import (
    HybridSearchResponse,
    HybridSearchService,
)
from app.services.reranker_service import RerankerUnavailableError
from app.services.observability_service import (
    current_trace_id,
    trace_span,
)


logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/v1",
    tags=["Search"],
)


def search_documents(
    hybrid_search_service: HybridSearchService,
    data: SearchRequest,
    scope: RetrievalScope,
) -> HybridSearchResponse:
    """在线程池中执行同步 Dense、BM25、RRF 和重排。"""

    with trace_span(
        "retrieval.search",
        {
            "strategy": data.strategy or "configured",
            "top_k": data.top_k,
        },
    ):
        return hybrid_search_service.search(
            query=data.query,
            strategy=data.strategy,
            dense_k=data.dense_k,
            bm25_k=data.bm25_k,
            top_k=data.top_k,
            rrf_k=data.rrf_k,
            rerank=data.rerank,
            scope=scope,
        )


@router.post("/search")
async def search_knowledge(
    data: SearchRequest,
    hybrid_search_service: HybridSearchService = Depends(
        get_hybrid_search_service
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """执行 Dense、BM25 或两者融合的高级检索。"""

    query = data.query.strip()
    if not query:
        raise HTTPException(
            status_code=422,
            detail="问题不能为空",
        )

    try:
        # 可信 ACL 范围来自 JWT + PostgreSQL，而不是前端请求体。
        scope = build_retrieval_scope(db, principal)

        response = await run_in_threadpool(
            search_documents,
            hybrid_search_service,
            data,
            scope,
        )

        # 防御权限在本次检索期间被撤销的情况。
        # 非完全原子；生产级强一致需 ACL 版本或快照事务。
        latest = build_retrieval_scope(db, principal)
        for result in response.results:
            doc_id = str(
                result.document.metadata.get("document_id") or ""
            )
            if doc_id not in latest.allowed_document_ids:
                raise HTTPException(
                    status_code=409,
                    detail="文档权限发生变化，请重新检索",
                )

    except HTTPException:
        raise

    except RetrievalAccessDenied as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="知识库索引尚不存在，请先上传文档",
        ) from exc

    except RerankerUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception("知识库高级检索失败")
        raise HTTPException(
            status_code=500,
            detail="知识库高级检索失败",
        ) from exc

    documents = [
        {
            "content": result.document.page_content,
            "document_id": result.document.metadata.get(
                "document_id"
            ),
            "chunk_id": result.document.metadata.get("chunk_id"),
            "source": result.document.metadata.get("source"),
            "page_number": result.document.metadata.get(
                "page_number"
            ),
            "distance": result.dense_score,
            "dense_score": result.dense_score,
            "dense_rank": result.dense_rank,
            "bm25_score": result.bm25_score,
            "bm25_rank": result.bm25_rank,
            "rrf_score": result.rrf_score,
            "rerank_score": result.rerank_score,
        }
        for result in response.results
    ]

    return {
        "query": query,
        "trace_id": current_trace_id(),
        "total_results": len(documents),
        "documents": documents,
        "retrieval": {
            "index_version": response.index_version,
            "strategy": response.strategy,
            "dense_k": response.dense_k,
            "bm25_k": response.bm25_k,
            "top_k": response.top_k,
            "rrf_k": response.rrf_k,
            "rerank": response.rerank,
            "cached": response.cached,
            "rerank_mode": (
                hybrid_search_service.reranker_service.mode
            ),
        },
    }
