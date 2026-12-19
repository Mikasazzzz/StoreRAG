"""Basic RAG 问答接口。

Basic RAG 采用一次检索、一次生成的最小流程，不执行 Agentic RAG 中的
检索质量判断、Query Rewrite 和答案证据复检。该接口复用应用启动时创建的
同一个 RAGService 实例，因此与 Agentic RAG 共享 FAISS、Embedding 和 LLM。
"""

import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.security.dependencies import get_current_principal
from app.security.policies import Principal
from app.services.conversation_acl_service import bind_conversation
from app.services.retrieval_acl_service import (
    RetrievalAccessDenied,
    build_retrieval_scope,
)
from app.services.rag_request_acl_service import (
    RetrievalPermissionChanged,
    verify_scope_unchanged,
)

from app.dependencies import (
    get_conversation_memory_service,
    get_rag_service,
)
from app.schemas.chat import ChatRequest, RAGResponse
from app.services.rag_service import RAGService
from app.services.reranker_service import RerankerUnavailableError
from app.services.conversation_memory_service import (
    ConversationMemoryService,
)
from app.services.observability_service import (
    current_trace,
    current_trace_id,
    trace_span,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1",
    tags=["Basic RAG"],
)


@router.post("/basic-rag", response_model=RAGResponse)
def basic_rag(
    data: ChatRequest,
    rag_service: RAGService = Depends(get_rag_service),
    conversation_memory: ConversationMemoryService = Depends(
        get_conversation_memory_service
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """使用 Basic RAG 策略回答用户问题。

    实现步骤：
    1. 清理并校验用户问题，防止仅包含空白字符的请求进入检索流程。
    2. 调用共享 RAGService 的 ask_with_sources() 完成一次检索和一次生成。
    3. 将索引不存在等异常转换成明确的 HTTP 状态码。
    4. 返回与 Agentic RAG 一致的答案、来源和元数据结构，方便对比运行器统计。
    """

    # 用户输入可能只包含空格，因此 Pydantic 长度校验后仍需 strip 再检查。
    question = data.question.strip()

    if not question:
        raise HTTPException(
            status_code=422,
            detail="问题不能为空",
        )

    try:
        scope = build_retrieval_scope(db, principal)
        bound = bind_conversation(data.conversation_id, scope)

        started_at = time.perf_counter()
        with trace_span("conversation.prepare"):
            prepared = conversation_memory.prepare_context(
                bound.storage_id,
                question,
            )
        active_trace = current_trace()
        if active_trace is not None:
            active_trace.conversation_id = (
                prepared.conversation_id
            )
        result = rag_service.ask_with_sources(
            question,
            strategy=data.strategy,
            dense_k=data.dense_k,
            bm25_k=data.bm25_k,
            top_k=data.top_k,
            rrf_k=data.rrf_k,
            rerank=data.rerank,
            retrieval_query=prepared.search_query,
            conversation_context=prepared.context_text,
            scope=scope,
        )

        verify_scope_unchanged(db, principal, scope)
        duration_ms = (time.perf_counter() - started_at) * 1000

    except HTTPException:
        raise

    except RetrievalPermissionChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    except (RetrievalAccessDenied, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="知识库索引不存在，请先上传文档",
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
        logger.exception("Basic RAG 问答失败")
        raise HTTPException(
            status_code=500,
            detail="Basic RAG 问答失败",
        ) from exc

    try:
        with trace_span("conversation.append"):
            conversation_memory.append_turn(
                prepared.conversation_id,
                question,
                result["answer"],
            )
    except Exception:
        logger.exception("保存多轮会话失败")

    return {
        "question": question,
        "answer": result["answer"],
        "sources": result.get("sources", []),
        # Basic RAG 没有相关性判断和答案自检节点，因此对应字段返回 None。
        # 重试次数固定为 0，使两个接口可以写入同一张对比表。
        "metadata": {
            "rag_type": "basic",
            "search_query": prepared.search_query,
            "retrieval_retries": 0,
            "generation_retries": 0,
            "is_relevant": None,
            "is_grounded": None,
            "duration_ms": round(duration_ms, 2),
            "retrieval": result["retrieval"],
            "conversation_id": bound.public_id,
            "trace_id": current_trace_id(),
        },
    }
