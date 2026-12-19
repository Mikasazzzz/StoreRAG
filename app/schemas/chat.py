
"""Basic RAG 和 Agentic RAG 共用的请求、响应数据模型。"""

from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """问答请求：普通检索参数与可选的 Neo4j 多跳检索开关。"""

    question: str = Field(min_length=1, max_length=2000)

    # 普通 RAG 的检索策略。图检索通过 use_multi_hop 开启，
    # 不要求调用方把 strategy 设置成 graph。
    strategy: Literal["dense", "hybrid"] | None = None
    dense_k: int = Field(default=10, ge=1, le=100)
    bm25_k: int = Field(default=10, ge=1, le=100)
    top_k: int = Field(default=3, ge=1, le=20)
    rrf_k: int = Field(default=60, ge=1)
    rerank: bool | None = None
    retrieval_mode: Literal[
        "auto",
        "hybrid",
        "graph",
    ] = Field(
        default="auto",
        description=(
            "auto 自动判断；hybrid 强制混合检索；"
            "graph 强制 Neo4j 图检索"
        ),
    )

    use_multi_query: bool = Field(
        default=True,
        description="普通检索首次不相关时启用 Multi-Query 补救",
    )
    use_multi_hop: bool = Field(
        default=False,
        description="启用 Neo4j 图数据库路径多跳检索（仅 Agentic RAG）",
    )
    max_hops: int = Field(
        default=3,
        ge=2,
        le=4,
        description="Neo4j 图路径最多允许经过的关系边数",
    )
    conversation_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=64,
    )
    


class RetrievalMetadata(BaseModel):
    """实际检索策略、参数和多跳图路径的执行信息。"""

    # graph 是服务器实际采用的检索方式，不是 ChatRequest.strategy 的选项。
    strategy: Literal["dense", "bm25", "hybrid", "graph"]
    dense_k: int
    bm25_k: int
    top_k: int
    rrf_k: int
    rerank: bool
    index_version: str | None = None
    cached: bool = False
    multi_query: bool = False
    queries: list[str] = Field(default_factory=list)
    retrieval_skipped: bool = False

    # 保留旧多跳元数据字段以兼容现有调用及测试。
    multi_hop: bool = False
    hop_count: int = Field(default=0, ge=0)
    hop_queries: list[str] = Field(default_factory=list)
    hop_complete: bool | None = None
    hop_details: list[dict] = Field(default_factory=list)

    # 新增 Neo4j 图路径信息。
    graph_path_count: int = Field(default=0, ge=0)
    graph_paths: list[dict] = Field(default_factory=list)

    graph_query_plan: dict | None = None

    route_mode: Literal[
        "auto",
        "hybrid",
        "graph",
    ] | None = None

    route_selected: Literal[
        "hybrid",
        "graph",
    ] | None = None

    route_method: Literal[
        "manual",
        "llm",
        "fallback",
    ] | None = None

    route_reason: str | None = None

    route_fallback: bool = False

    graph_match_mode: Literal[
        "no_anchor",
        "strict",
        "fallback",
    ] | None = None

    graph_candidate_count: int = Field(
        default=0,
        ge=0,
    )


class RAGMetadata(BaseModel):
    """一次 Basic/Agentic RAG 请求的运行指标。"""

    rag_type: Literal["basic", "agentic"]
    search_query: str
    retrieval_retries: int = 0
    generation_retries: int = 0
    is_relevant: bool | None = None
    is_grounded: bool | None = None
    duration_ms: float
    retrieval: RetrievalMetadata
    intent: (
        Literal[
            "greeting",
            "chitchat",
            "knowledge_query",
            "clarification",
            "policy_refusal",
            "unsupported_action",
        ]
        | None
    ) = None
    router_method: str | None = None
    intent_reason: str | None = None
    conversation_id: str | None = None
    trace_id: str | None = None


class RAGResponse(BaseModel):
    """Basic RAG 和 Agentic RAG 共用的响应结构。"""

    question: str
    answer: str
    sources: list[dict]
    metadata: RAGMetadata