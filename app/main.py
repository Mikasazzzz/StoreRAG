from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.api.test import router as test_router
from app.api.documents import router as documents_router
from app.api.search import router as search_router
from app.api.chat import router as chat_router
from app.api.basic_rag import router as basic_rag_router
from app.api.cache import router as cache_router
from app.api.health import router as health_router
from app.api.observability import router as observability_router
from app.api.tools import router as tools_router

from app.middleware.observability import ObservabilityMiddleware

from app.core.config import get_settings
from app.core.deployment import validate_deployment
from app.services.rag_graph_acl import build_rag_graph

from app.services.embedding_service import EmbeddingService
from app.services.faiss_service import FAISSService
from app.services.context_service import ContextService
from app.services.rag_service import RAGService
from app.services.document_service import DocumentService
from app.services.document_pipeline import DocumentPipeline
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.document_deletion_service import (
    DocumentDeletionService,
)

from app.repositories.document_repository import DocumentRepository
from app.db.session import SessionLocal

from app.services.document_reconciliation_service import (
    DocumentReconciliationService,
)

from app.services.cache_service import CacheService
from app.services.reranker_service import RerankerService
from app.services.hybrid_search_service import HybridSearchService
from app.services.multi_query_service import MultiQueryService
from app.services.intent_router_service import IntentRouterService
from app.services.capability_service import CapabilityService

from app.services.conversation_memory_service import (
    ConversationMemoryService,
)

from app.services.observability_service import ObservabilityService
from app.services.tool_gateway_service import ToolGatewayService

from app.services.multi_hop_service import MultiHopSearchService

# 新增：自动检索路由服务
from app.services.retrieval_router_service import (
    RetrievalRouterService,
)

from app.services.graph_store_service import GraphStoreService

from app.services.knowledge_extraction_service import (
    KnowledgeExtractionService,
)

from app.services.graph_index_service import GraphIndexService
from app.services.graph_retrieval_service import GraphRetrievalService

from app.api.auth import router as auth_router
from app.api.conversations import router as conversations_router

from app.models.identity import (
    User,
    Organization,
    Membership,
)

from app.security.policies import (
    Action,
    Principal,
    Role,
)

from app.services.document_authorization_service import (
    DocumentAuthorizationService,
)

from app.services.tool_gateway_service import (
    ToolActor,
    ToolPermissionError,
)

from app.services.graph_acl_wiring import (
    resolve_document_organization,
)

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """创建并管理 KnowFlow 应用级共享服务。

    Embedding、FAISS、LLM、检索器、LangGraph、
    Neo4j 和会话服务只在应用启动时初始化一次。
    """

    validate_deployment(settings)

    logger.info(
        "正在初始化 KnowFlow 共享服务，部署档位：%s",
        settings.DEPLOYMENT_PROFILE,
    )

    # ========================================================
    # 1. 初始化 Embedding 模型
    # ========================================================

    embedding_service = EmbeddingService(
        model_name=settings.EMBEDDING_MODEL_PATH,
        device=settings.EMBEDDING_DEVICE,
    )

    # ========================================================
    # 2. 初始化 Redis 缓存
    # ========================================================

    cache_service = CacheService(
        redis_url=settings.REDIS_URL,
        ttl=settings.REDIS_CACHE_TTL,
    )

    # ========================================================
    # 3. 初始化 Reranker
    # ========================================================

    reranker_service = RerankerService(
        enabled=settings.RERANK_ENABLED,
        model_path=settings.RERANKER_MODEL_PATH,
        device=settings.RERANKER_DEVICE,
    )

    # ========================================================
    # 4. 初始化可观测性
    # ========================================================

    excluded_paths = tuple(
        path.strip()
        for path in settings.OBSERVABILITY_EXCLUDED_PATHS.split(",")
        if path.strip()
    )

    observability_service = ObservabilityService(
        enabled=settings.OBSERVABILITY_ENABLED,
        max_recent_traces=(
            settings.OBSERVABILITY_MAX_RECENT_TRACES
        ),
        max_spans_per_trace=(
            settings.OBSERVABILITY_MAX_SPANS_PER_TRACE
        ),
        input_cost_per_million=(
            settings.LLM_INPUT_COST_PER_MILLION_TOKENS
        ),
        output_cost_per_million=(
            settings.LLM_OUTPUT_COST_PER_MILLION_TOKENS
        ),
        excluded_path_prefixes=excluded_paths,
    )

    # ========================================================
    # 5. 初始化 FAISS 向量检索
    # ========================================================

    faiss_service = FAISSService(
        index_dir=settings.FAISS_INDEX_DIR,
        embedding_service=embedding_service,
        cache_service=cache_service,
    )

    # ========================================================
    # 6. 初始化 Hybrid Search
    # ========================================================

    hybrid_search_service = HybridSearchService(
        faiss_service=faiss_service,
        bm25_service=None,
        reranker_service=reranker_service,
        cache_service=cache_service,
        dense_k=settings.RETRIEVAL_DENSE_K,
        bm25_k=settings.RETRIEVAL_BM25_K,
        top_k=settings.RETRIEVAL_FINAL_K,
        rrf_k=settings.RETRIEVAL_RRF_K,
        default_strategy=settings.RETRIEVAL_STRATEGY,
        rerank_enabled=settings.RERANK_ENABLED,
    )

    # ========================================================
    # 7. 初始化 ContextService
    # ========================================================

    context_service = ContextService(
        hybrid_search_service=hybrid_search_service,
    )

    # ========================================================
    # 8. 初始化 RAGService 和 LLM
    # ========================================================

    rag_service = RAGService(
        context_service=context_service,
        llm_callbacks=[
            observability_service.llm_callback
        ],
    )

    # ========================================================
    # 9. 初始化 Multi-Query 检索服务
    # ========================================================

    multi_query_service = MultiQueryService(
        hybrid_search_service=hybrid_search_service,
        reranker_service=reranker_service,
        cache_service=cache_service,
        llm=rag_service.llm,
    )

    # ========================================================
    # 10. 保留原有迭代式 Multi-Hop 服务实例
    # ========================================================

    multi_hop_service = MultiHopSearchService(
        context_service=context_service,
        llm=rag_service.llm,
    )

    # ========================================================
    # 11. 初始化 IntentRouterService
    # ========================================================

    intent_router_service = IntentRouterService(
        llm=rag_service.llm,
    )

    # ========================================================
    # 12. 新增 RetrievalRouterService 自动检索路由
    # ========================================================

    retrieval_router_service = RetrievalRouterService(
        llm=rag_service.llm,
    )

    # ========================================================
    # 13. 初始化多轮会话记忆
    # ========================================================

    conversation_memory_service = ConversationMemoryService(
        cache_service=cache_service,
        llm=rag_service.llm,
        enabled=settings.CONVERSATION_ENABLED,
        ttl_seconds=settings.CONVERSATION_TTL_SECONDS,
        max_turns=settings.CONVERSATION_MAX_TURNS,
        keep_recent_turns=(
            settings.CONVERSATION_KEEP_RECENT_TURNS
        ),
        max_tokens=settings.CONVERSATION_MAX_TOKENS,
        summary_max_chars=(
            settings.CONVERSATION_SUMMARY_MAX_CHARS
        ),
    )

    # ========================================================
    # 14. 初始化 Neo4j 图数据库相关服务
    # ========================================================

    graph_store = None
    graph_indexer = None
    graph_retriever = None

    if settings.NEO4J_ENABLED:

        graph_store = GraphStoreService(
            uri=settings.NEO4J_URI,
            username=settings.NEO4J_USERNAME,
            password=settings.NEO4J_PASSWORD,
            database=settings.NEO4J_DATABASE,
        )

        try:
            graph_store.initialize()

        except Exception:
            graph_store.close()
            raise

        # 用于文档上传时的实体关系抽取
        graph_extractor = KnowledgeExtractionService(
            llm=rag_service.llm,
        )

        # 将实体和关系写入 Neo4j
        graph_indexer = GraphIndexService(
            store=graph_store,
            extractor=graph_extractor,
            max_chunks=settings.GRAPH_MAX_INDEX_CHUNKS,
            resolve_document_organization=(
                lambda document_id: resolve_document_organization(
                    SessionLocal,
                    document_id,
                )
            ),
        )

        # 提问时执行 Neo4j 路径检索
        graph_retriever = GraphRetrievalService(
            store=graph_store,
            llm=rag_service.llm,
        )

        logger.info(
            "Neo4j 知识图谱服务初始化完成"
        )

    # ========================================================
    # 15. 构建 LangGraph 工作流
    # ========================================================

    # 新增 retrieval_router_service 参数。
    # IntentRouter 先判断是否为知识查询；
    # RetrievalRouter 再决定 Hybrid 或 Graph。

    graph = build_rag_graph(
        rag_service=rag_service,
        multi_query_service=multi_query_service,
        intent_router_service=intent_router_service,
        graph_retriever=graph_retriever,
        retrieval_router_service=retrieval_router_service,
    )

    # ========================================================
    # 16. 初始化文档入库服务
    # ========================================================

    ingestion_service = DocumentIngestionService(
        document_service=DocumentService(),
        pipeline=DocumentPipeline(),
        faiss_service=faiss_service,
        session_factory=SessionLocal,
        graph_indexer=graph_indexer,
    )

    # ========================================================
    # 17. 初始化文档删除服务
    # ========================================================

    deletion_service = DocumentDeletionService(
        faiss_service=faiss_service,
        session_factory=SessionLocal,
        graph_store=graph_store,
    )

    # ========================================================
    # 18. 初始化受控工具网关
    # ========================================================

    def inspect_document(document_id: str) -> dict | None:

        with SessionLocal() as db:
            document = DocumentRepository(db).get_by_id(
                document_id
            )

            if document is None:
                return None

            return {
                "document_id": document.document_id,
                "filename": document.filename,
                "status": document.status,
                "total_chunks": document.total_chunks,
            }
    def authorize_document_delete(
    actor: ToolActor,
    document_id: str,
) -> None:
        """从 PostgreSQL 核实身份及目标文档的删除权限。"""
    
        if not actor.organization_id:
            raise ToolPermissionError(
                "缺少可信的组织身份"
            )
    
        with SessionLocal() as db:
    
            user = db.get(
                User,
                actor.actor_id,
            )
    
            organization = db.get(
                Organization,
                actor.organization_id,
            )
    
            membership = db.get(
                Membership,
                (
                    actor.actor_id,
                    actor.organization_id,
                ),
            )
    
            if (
                user is None
                or not user.is_active
                or organization is None
                or not organization.is_active
                or membership is None
                or not membership.is_active
            ):
                raise ToolPermissionError(
                    "用户或组织成员资格已失效"
                )
    
            try:
                actual_role = Role(
                    membership.role
                )
            except ValueError as exc:
                raise ToolPermissionError(
                    "用户角色无效"
                ) from exc
    
            # 防止内部代码传入过时或伪造的角色。
            if actual_role.value != actor.role:
                raise ToolPermissionError(
                    "操作角色与数据库不一致"
                )
    
            principal = Principal(
                user_id=user.id,
                organization_id=organization.id,
                role=actual_role,
                is_active=True,
            )
    
            authorization = DocumentAuthorizationService(db)
    
            if not authorization.allowed(
                principal,
                Action.DELETE_DOCUMENT,
                document_id,
            ):
                raise ToolPermissionError(
                    "文档不存在或无权删除"
                )

    tool_gateway_service = ToolGatewayService(
        inspect_document=inspect_document,
        delete_document=deletion_service.delete_document,
        authorize_document_delete=authorize_document_delete,
        cache_service=cache_service,
        allowed_roles=tuple(
            role.strip()
            for role in settings.TOOL_ALLOWED_ROLES.split(",")
            if role.strip()
        ),
        write_enabled=settings.TOOL_WRITE_ENABLED,
        confirmation_ttl_seconds=(
            settings.TOOL_CONFIRMATION_TTL_SECONDS
        ),
        operation_ttl_seconds=(
            settings.TOOL_OPERATION_TTL_SECONDS
        ),
        audit_max_events=settings.TOOL_AUDIT_MAX_EVENTS,
        max_local_operations=settings.TOOL_MAX_OPERATIONS,
    )

    # ========================================================
    # 19. 初始化 CapabilityService
    # ========================================================

    capability_service = CapabilityService(
        settings=settings,
        session_factory=SessionLocal,
        faiss_service=faiss_service,
        cache_service=cache_service,
        reranker_service=reranker_service,
        observability_service=observability_service,
        tool_gateway_service=tool_gateway_service,
    )

    # ========================================================
    # 20. 将共享服务注册到 app.state
    # ========================================================

    app.state.multi_hop_service = multi_hop_service
    app.state.faiss_service = faiss_service
    app.state.cache_service = cache_service
    app.state.reranker_service = reranker_service
    app.state.hybrid_search_service = hybrid_search_service
    app.state.multi_query_service = multi_query_service
    app.state.intent_router_service = intent_router_service

    # 新增：注册自动路由服务
    app.state.retrieval_router_service = (
        retrieval_router_service
    )

    app.state.conversation_memory_service = (
        conversation_memory_service
    )

    app.state.capability_service = capability_service
    app.state.observability_service = observability_service
    app.state.tool_gateway_service = tool_gateway_service

    app.state.rag_service = rag_service
    app.state.rag_graph = graph

    app.state.document_ingestion_service = ingestion_service

    app.state.graph_store = graph_store
    app.state.graph_indexer = graph_indexer
    app.state.graph_retriever = graph_retriever

    logger.info(
        "KnowFlow 共享服务初始化完成"
    )

    # ========================================================
    # 21. 恢复尚未完成的文档处理
    # ========================================================

    reconciliation_service = DocumentReconciliationService(
        faiss_service=faiss_service,
        session_factory=SessionLocal,
    )

    await run_in_threadpool(
        reconciliation_service.recover_unfinished_documents,
        ingestion_service,
    )

    # FastAPI 正式开始处理请求
    yield

    # ========================================================
    # 22. FastAPI 关闭时清理共享服务
    # ========================================================

    del app.state.document_ingestion_service
    del app.state.rag_graph
    del app.state.rag_service

    del app.state.conversation_memory_service
    del app.state.capability_service
    del app.state.observability_service
    del app.state.tool_gateway_service

    del app.state.intent_router_service
    del app.state.retrieval_router_service

    del app.state.multi_hop_service
    del app.state.multi_query_service

    del app.state.hybrid_search_service
    del app.state.reranker_service
    del app.state.faiss_service
    del app.state.cache_service

    del app.state.graph_retriever
    del app.state.graph_indexer
    del app.state.graph_store

    if graph_store is not None:
        graph_store.close()

    cache_service.close()

    logger.info(
        "KnowFlow 共享服务已释放"
    )


# ============================================================
# 23. 创建 FastAPI 应用
# ============================================================

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Enterprise Agentic RAG Knowledge Base",
    lifespan=lifespan,
)

app.add_middleware(
    ObservabilityMiddleware
)

_cors_origins = [
    origin.strip()
    for origin in settings.CORS_ORIGINS.split(",")
    if origin.strip()
]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )


# ============================================================
# 24. 注册 API 路由
# ============================================================

app.include_router(test_router)
app.include_router(documents_router)
app.include_router(search_router)
app.include_router(chat_router)
app.include_router(basic_rag_router)
app.include_router(cache_router)
app.include_router(health_router)
app.include_router(observability_router)
app.include_router(tools_router)
app.include_router(auth_router)
app.include_router(conversations_router)