"""KnowFlow 共享服务依赖与可信工具身份。"""

from fastapi import Depends, HTTPException, Request

from app.services.document_ingestion_service import (
    DocumentIngestionService,
)
from app.services.faiss_service import FAISSService
from app.services.rag_service import RAGService
from app.services.cache_service import CacheService
from app.services.hybrid_search_service import HybridSearchService
from app.services.multi_query_service import MultiQueryService
from app.services.capability_service import CapabilityService
from app.services.conversation_memory_service import (
    ConversationMemoryService,
)
from app.services.observability_service import (
    ObservabilityService,
)
from app.services.tool_gateway_service import (
    ToolActor,
    ToolDisabledError,
    ToolGatewayService,
    ToolPermissionError,
)

# 新增：经过 JWT 和 PostgreSQL 验证的用户身份
from app.security.dependencies import get_current_principal
from app.security.policies import Principal


# ============================================================
# 1. FAISS 服务
# ============================================================

def get_faiss_service(request: Request) -> FAISSService:
    """返回 lifespan 中创建的共享 FAISS 服务。"""
    return request.app.state.faiss_service


# ============================================================
# 2. LangGraph 工作流
# ============================================================

def get_rag_graph(request: Request):
    """返回启动时编译好的 Agentic RAG LangGraph。"""
    return request.app.state.rag_graph


# ============================================================
# 3. RAGService
# ============================================================

def get_rag_service(request: Request) -> RAGService:
    """返回 Basic RAG 和 Agentic RAG 共用的 RAGService。"""
    return request.app.state.rag_service


# ============================================================
# 4. Redis 缓存
# ============================================================

def get_cache_service(request: Request) -> CacheService:
    """返回应用级 Redis 缓存服务。"""
    return request.app.state.cache_service


# ============================================================
# 5. Hybrid Search
# ============================================================

def get_hybrid_search_service(
    request: Request,
) -> HybridSearchService:
    """返回应用级双路混合检索服务。"""
    return request.app.state.hybrid_search_service


# ============================================================
# 6. Multi-Query
# ============================================================

def get_multi_query_service(
    request: Request,
) -> MultiQueryService:
    """返回应用级 Multi-Query 检索服务。"""
    return request.app.state.multi_query_service


# ============================================================
# 7. 能力探测
# ============================================================

def get_capability_service(
    request: Request,
) -> CapabilityService:
    """返回应用级能力探测服务。"""
    return request.app.state.capability_service


# ============================================================
# 8. 多轮会话记忆
# ============================================================

def get_conversation_memory_service(
    request: Request,
) -> ConversationMemoryService:
    """返回多轮会话记忆服务。"""
    return request.app.state.conversation_memory_service


# ============================================================
# 9. 可观测性
# ============================================================

def get_observability_service(
    request: Request,
) -> ObservabilityService:
    """返回请求级 Trace 和指标服务。"""
    return request.app.state.observability_service


def get_intent_router_service(request: Request):
    """返回应用级意图路由服务。"""

    return request.app.state.intent_router_service


# ============================================================
# 10. Tool Gateway
# ============================================================

def get_tool_gateway_service(
    request: Request,
) -> ToolGatewayService:
    """返回受控工具网关。"""
    return request.app.state.tool_gateway_service


# ============================================================
# 11. 可信工具操作者（JWT 版本）
# ============================================================

def get_tool_actor(
    principal: Principal = Depends(
        get_current_principal
    ),
) -> ToolActor:
    """从已经认证的 Principal 构建 ToolActor。

    身份来源：
    JWT -> 用户数据库 -> 组织成员资格 -> Principal。

    不再接受：
    X-KnowFlow-User
    X-KnowFlow-Role
    """

    return ToolActor(
        actor_id=principal.user_id,
        role=principal.role.value,
        organization_id=principal.organization_id,
    )


# ============================================================
# 12. 管理员工具权限
# ============================================================

def get_admin_tool_actor(
    actor: ToolActor = Depends(get_tool_actor),
    service: ToolGatewayService = Depends(
        get_tool_gateway_service
    ),
) -> ToolActor:
    """仅允许满足 ToolGateway 管理权限的操作者。"""

    try:
        service.authorize_admin(actor)

    except ToolDisabledError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    except ToolPermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    return actor


# ============================================================
# 13. 文档入库服务
# ============================================================

def get_document_ingestion_service(
    request: Request,
) -> DocumentIngestionService:
    """返回应用级文档入库服务。"""

    return request.app.state.document_ingestion_service


# ============================================================
# 14. Neo4j 图数据库
# ============================================================

def get_graph_store(request: Request):
    """获取应用共享的 Neo4j 图存储服务。"""

    return getattr(
        request.app.state,
        "graph_store",
        None,
    )