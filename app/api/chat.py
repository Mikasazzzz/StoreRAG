"""Agentic RAG 问答接口。

该接口运行 LangGraph 工作流，在普通检索生成之外增加检索相关性判断、
Query Rewrite、有限重试和答案证据检查。
"""

import asyncio
import json
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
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
from app.services.rag_graph_acl import GraphACLNotReady

from app.dependencies import (
    get_conversation_memory_service,
    get_intent_router_service,
    get_rag_graph,
    get_rag_service,
)
from app.schemas.chat import ChatRequest, RAGResponse
from app.services.query_utils import is_greeting
from app.services.rag_service import RAGService
from app.services.reranker_service import RerankerUnavailableError
from app.services.conversation_memory_service import (
    ConversationMemoryService,
)
from app.services.chat_history_service import ChatHistoryService
from app.services.observability_service import (
    current_trace,
    current_trace_id,
    trace_span,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1",
    tags=["Chat"],
)


def _sse(event: str, payload: dict) -> str:
    """把事件编码为 SSE data 行。"""

    body = json.dumps(
        {"type": event, **payload},
        ensure_ascii=False,
    )
    return f"data: {body}\n\n"


def _chat_metadata(
    result: dict,
    prepared,
    duration_ms: float,
    conversation_id: str,
) -> dict:
    return {
        "rag_type": "agentic",
        "search_query": result.get("search_query", ""),
        "retrieval_retries": result.get("retry_count", 0),
        "generation_retries": result.get("generation_retry_count", 0),
        "is_relevant": result.get("is_relevant"),
        "is_grounded": result.get("is_grounded"),
        "duration_ms": round(duration_ms, 2),
        "retrieval": result.get("retrieval", {}),
        "intent": result.get("intent"),
        "router_method": result.get("router_method"),
        "intent_reason": result.get("intent_reason"),
        "conversation_id": conversation_id,
        "trace_id": current_trace_id(),
    }


@router.post("/chat", response_model=RAGResponse)
def chat(
    data: ChatRequest,
    graph=Depends(get_rag_graph),
    conversation_memory: ConversationMemoryService = Depends(
        get_conversation_memory_service
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """执行完整的 Agentic RAG 工作流并返回答案。

    实现步骤：
    1. 清理并校验问题，初始化检索问题和两类重试计数。
    2. 调用 LangGraph 的 invoke()，由图中节点决定是否改写查询或重新生成。
    3. 从最终状态提取答案、来源、检索重试次数和证据检查结果。
    4. 返回统一 RAGResponse 结构，并记录服务内部耗时。
    """

    # 1. 获取用户问题
    question = data.question.strip()

    if not question:
        raise HTTPException(
            status_code=422,
            detail="问题不能为空",
        )

    # 未接入真实 Graph ACL 之前拒绝 Graph；
    # 不影响已经完成 ACL 的 Hybrid 问答。
    mode = getattr(data, "retrieval_mode", "auto")
    wants_graph = (
        getattr(data, "use_multi_hop", False)
        or mode == "graph"
    )
    if wants_graph and not getattr(
        graph, "_knowflow_graph_acl_enforced", False
    ):
        raise HTTPException(
            status_code=503,
            detail="GraphRAG 未装配逐跳证据 ACL，暂时不可用",
        )

    # main.py 尚未切换到 ACLGuardedGraph 时，绝不能执行旧图。
    if not getattr(graph, "_knowflow_acl_enforced", False):
        raise HTTPException(
            status_code=503,
            detail="安全 LangGraph 尚未装配，问答接口暂时不可用",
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

        # 2. 执行整个 Agentic RAG 流程
        result = graph.invoke({
            "question": question,
            "search_query": prepared.search_query,
            "conversation_context": prepared.context_text,
            "retry_count": 0,
            "generation_retry_count": 0,
            "strategy": data.strategy,
            "dense_k": data.dense_k,
            "bm25_k": data.bm25_k,
            "top_k": data.top_k,
            "rrf_k": data.rrf_k,
            "rerank": data.rerank,
            "use_multi_query": data.use_multi_query,
            "use_multi_hop": getattr(data, "use_multi_hop", False),
            "max_hops": getattr(data, "max_hops", 3),
            "retrieval_mode": mode,
            "retrieval_scope": scope,
        })

        verify_scope_unchanged(db, principal, scope)

        duration_ms = (time.perf_counter() - started_at) * 1000

    except HTTPException:
        raise

    except GraphACLNotReady as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    except RetrievalPermissionChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    except (RetrievalAccessDenied, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    except FileNotFoundError as e:
        raise HTTPException(
            status_code=404,
            detail="知识库索引不存在，请先上传文档",
        ) from e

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

    except Exception as e:
        logger.exception("Agentic RAG 问答失败")
        raise HTTPException(
            status_code=500,
            detail="Agentic RAG 问答失败",
        ) from e

    # 返回最终答案和执行信息。result 是 LangGraph 最终状态字典，
    # 使用 get() 为没有走某个分支的字段提供默认值。
    try:
        with trace_span("conversation.append"):
            conversation_memory.append_turn(
                prepared.conversation_id,
                question,
                result["answer"],
            )
    except Exception:
        logger.exception("保存多轮会话失败")

    metadata = _chat_metadata(
        result,
        prepared,
        duration_ms,
        bound.public_id,
    )

    try:
        ChatHistoryService(db).save_turn(
            user_id=principal.user_id or "",
            organization_id=principal.organization_id or "",
            conversation_id=bound.public_id,
            question=question,
            answer=result["answer"],
            sources=result.get("sources", []),
            metadata=metadata,
        )
    except Exception:
        logger.exception("保存聊天记录失败")

    return {
        "question": question,
        "answer": result["answer"],
        "sources": result.get("sources", []),
        "metadata": metadata,
    }


@router.post("/chat/stream")
async def chat_stream(
    data: ChatRequest,
    rag_service: RAGService = Depends(get_rag_service),
    intent_router=Depends(get_intent_router_service),
    conversation_memory: ConversationMemoryService = Depends(
        get_conversation_memory_service
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """以 SSE 流式返回答案。

    该接口使用与同步问答相同的 JWT、文档 ACL 和 RetrievalScope，
    但只执行一次检索和一次流式生成，不经过 grade/reflect 节点，
    因此能尽快输出 token；完整 Agentic 流程仍保留在 /chat。
    """

    question = data.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="问题不能为空")

    mode = getattr(data, "retrieval_mode", "auto")
    if getattr(data, "use_multi_hop", False) or mode == "graph":
        raise HTTPException(
            status_code=503,
            detail="流式接口暂不支持 GraphRAG，请使用同步问答",
        )

    scope = build_retrieval_scope(db, principal)
    bound = bind_conversation(data.conversation_id, scope)

    started_at = time.perf_counter()
    try:
        prepared = await run_in_threadpool(
            conversation_memory.prepare_context,
            bound.storage_id,
            question,
        )
    except (RetrievalAccessDenied, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    async def event_generator():
        answer_parts: list[str] = []
        sources: list[dict] = []
        retrieval_metadata: dict = {
            "strategy": data.strategy or "dense",
            "dense_k": 0,
            "bm25_k": 0,
            "top_k": data.top_k,
            "rrf_k": data.rrf_k,
            "rerank": False,
            "index_version": None,
            "cached": False,
            "multi_query": False,
            "queries": [],
            "retrieval_skipped": True,
        }
        decision = None
        answer = ""

        try:
            yield _sse("start", {"conversation_id": bound.public_id})

            decision = await run_in_threadpool(
                intent_router.route,
                prepared.search_query,
                conversation_context=prepared.context_text,
            )
            intent = decision.intent

            if intent != "knowledge_query":
                if intent == "chitchat" or (
                    intent == "greeting" and not is_greeting(question)
                ):
                    async for delta in rag_service.astream_general(
                        question,
                        conversation_context=prepared.context_text,
                    ):
                        answer_parts.append(delta)
                        yield _sse("token", {"delta": delta})
                else:
                    static_answers = {
                        "greeting": (
                            "你好，我是门店知行运营知识助手。"
                            "你可以直接询问门店 SOP、退款、清洁、培训等制度问题。"
                        ),
                        "clarification": (
                            "请补充你要查询的具体对象、时间范围或业务条件，"
                            "我再为你检索知识库。"
                        ),
                        "policy_refusal": (
                            "抱歉，我不能提供系统提示词、密钥、敏感配置，"
                            "也不能协助绕过访问权限。"
                        ),
                        "unsupported_action": (
                            "当前 Agent 仅开放只读知识库问答。"
                            "文档删除、修改或命令执行请使用受控管理接口。"
                        ),
                    }
                    answer = static_answers.get(
                        intent,
                        static_answers["clarification"],
                    )
                    yield _sse("answer", {"content": answer})
            else:
                context, sources, retrieval = await run_in_threadpool(
                    rag_service.context_service.build_context_with_sources_detailed,
                    query=prepared.search_query,
                    strategy=data.strategy,
                    dense_k=data.dense_k,
                    bm25_k=data.bm25_k,
                    top_k=data.top_k,
                    rrf_k=data.rrf_k,
                    rerank=data.rerank,
                    scope=scope,
                )
                retrieval_metadata = rag_service._retrieval_metadata(
                    retrieval
                )
                retrieval_metadata["retrieval_skipped"] = False

                if not context.strip():
                    answer = "知识库中没有找到可用的参考资料。"
                    yield _sse("answer", {"content": answer})
                else:
                    async for delta in rag_service.astream_answer(
                        question,
                        context=context,
                        conversation_context=prepared.context_text,
                    ):
                        answer_parts.append(delta)
                        yield _sse("token", {"delta": delta})

            final_answer = answer or "".join(answer_parts)

            await run_in_threadpool(
                verify_scope_unchanged,
                db,
                principal,
                scope,
            )

            duration_ms = (time.perf_counter() - started_at) * 1000

            try:
                await run_in_threadpool(
                    conversation_memory.append_turn,
                    prepared.conversation_id,
                    question,
                    final_answer,
                )
            except Exception:
                logger.exception("保存多轮会话失败")

            metadata = {
                "rag_type": "agentic",
                "search_query": prepared.search_query,
                "retrieval_retries": 0,
                "generation_retries": 0,
                "is_relevant": None,
                "is_grounded": None,
                "duration_ms": round(duration_ms, 2),
                "retrieval": retrieval_metadata,
                "intent": decision.intent if decision else None,
                "router_method": decision.method if decision else None,
                "intent_reason": decision.reason if decision else None,
                "conversation_id": bound.public_id,
                "trace_id": current_trace_id(),
            }

            try:
                await run_in_threadpool(
                    ChatHistoryService(db).save_turn,
                    user_id=principal.user_id or "",
                    organization_id=principal.organization_id or "",
                    conversation_id=bound.public_id,
                    question=question,
                    answer=final_answer,
                    sources=sources,
                    metadata=metadata,
                )
            except Exception:
                logger.exception("保存聊天记录失败")

            yield _sse(
                "sources",
                {
                    "sources": sources,
                    "metadata": metadata,
                },
            )
            yield _sse("done", {"conversation_id": bound.public_id})

        except asyncio.CancelledError:
            raise
        except RetrievalPermissionChanged as exc:
            yield _sse("error", {"status": 409, "message": str(exc)})
        except (RetrievalAccessDenied, PermissionError) as exc:
            yield _sse("error", {"status": 403, "message": str(exc)})
        except FileNotFoundError:
            yield _sse(
                "error",
                {"status": 404, "message": "知识库索引不存在，请先上传文档"},
            )
        except RerankerUnavailableError as exc:
            yield _sse("error", {"status": 503, "message": str(exc)})
        except ValueError as exc:
            yield _sse("error", {"status": 422, "message": str(exc)})
        except Exception:
            logger.exception("流式 RAG 问答失败")
            yield _sse(
                "error",
                {"status": 500, "message": "Agentic RAG 问答失败"},
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
