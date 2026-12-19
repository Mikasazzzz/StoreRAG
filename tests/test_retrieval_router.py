"""自动检索路由单元测试：不连接真实 Ollama、Neo4j 或 FAISS。"""

from types import SimpleNamespace

import pytest
from langchain_core.runnables import RunnableLambda

from app.services.rag_graph import build_rag_graph
from app.services.retrieval_router_service import RetrievalRouterService


class FakeContext:
    """代替真实 HybridSearchService，记录调用次数。"""

    def __init__(self):
        self.queries = []
        self.hybrid_search_service = SimpleNamespace(
            default_strategy="hybrid",
            top_k=3,
            rrf_k=60,
        )

    def build_context_with_sources_detailed(self, query, **kwargs):
        self.queries.append(query)

        retrieval = SimpleNamespace(
            strategy=kwargs.get("strategy") or "hybrid",
            dense_k=kwargs.get("dense_k", 10),
            bm25_k=kwargs.get("bm25_k", 10),
            top_k=kwargs.get("top_k", 3),
            rrf_k=kwargs.get("rrf_k", 60),
            rerank=bool(kwargs.get("rerank")),
            index_version="v1",
            cached=False,
        )

        return (
            "KnowFlow 是企业知识库系统，这是一段相关的 Hybrid 检索资料。",
            [{"source": "hybrid.txt"}],
            retrieval,
        )


class FakeGraphRetriever:
    """模拟 GraphRetrievalService，返回完整或不完整证据。"""

    def __init__(self, complete=True):
        self.complete = complete
        self.calls = []

    def search(self, question, max_hops=3):
        self.calls.append((question, max_hops))

        return SimpleNamespace(
            context=(
                "KnowFlow 由星河科技开发，星河科技 CTO 是张明。"
                if self.complete else ""
            ),
            sources=[
                {"source": "graph.txt"}
            ] if self.complete else [],
            complete=self.complete,
            retrieval={
                "strategy": "graph",
                "dense_k": 0,
                "bm25_k": 0,
                "top_k": 1 if self.complete else 0,
                "rrf_k": 0,
                "rerank": False,
                "index_version": None,
                "cached": False,
                "multi_query": False,
                "queries": [],
                "retrieval_skipped": False,
                "multi_hop": True,
                "hop_count": 2 if self.complete else 0,
                "hop_complete": self.complete,
                "graph_path_count": 1 if self.complete else 0,
                "graph_paths": [],
            },
        )


class FakeIntentRouter:
    """模拟意图识别服务。"""

    def __init__(self, intent="knowledge_query"):
        self.intent = intent

    def route(self, question):
        return SimpleNamespace(
            intent=self.intent,
            method="rule",
            reason="测试意图识别",
        )


class FakeRAG:
    """模拟相关性检查、答案生成和证据自检。"""

    def __init__(self):
        self.context_service = FakeContext()

        def llm_reply(prompt):
            system_text = prompt.to_messages()[0].content

            if "检索质量评估员" in system_text:
                return "相关"

            if "证据检查员" in system_text:
                return "通过"

            raise AssertionError(
                f"意外的 LLM Prompt: {system_text[:80]}"
            )

        self.llm = RunnableLambda(llm_reply)

        self.chain = RunnableLambda(
            lambda _: "这是根据证据生成的答案。"
        )


def run_case(
    *,
    router_output="graph",
    mode="auto",
    use_multi_hop=False,
    graph_complete=True,
    graph_enabled=True,
    intent="knowledge_query",
    question="开发 KnowFlow 的公司的 CTO 是谁？",
):
    """构造一次完整的模拟 LangGraph 问答。"""

    rag = FakeRAG()

    fake_graph = FakeGraphRetriever(
        complete=graph_complete
    )

    fake_router = RetrievalRouterService(
        llm=RunnableLambda(
            lambda _: router_output
        )
    )

    graph = build_rag_graph(
        rag_service=rag,
        intent_router_service=FakeIntentRouter(intent),
        graph_retriever=(
            fake_graph if graph_enabled else None
        ),
        retrieval_router_service=fake_router,
    )

    result = graph.invoke({
        "question": question,
        "search_query": question,
        "conversation_context": "",
        "retry_count": 0,
        "generation_retry_count": 0,
        "use_multi_query": False,
        "retrieval_mode": mode,
        "use_multi_hop": use_multi_hop,
        "max_hops": 3,
    })

    return result, rag.context_service, fake_graph


# ------------------------------------------------------------
# 测试 1：自动选择 Neo4j Graph
# ------------------------------------------------------------

def test_auto_selects_graph():
    result, context, graph = run_case(
        router_output="graph"
    )

    assert len(graph.calls) == 1
    assert context.queries == []

    assert result["retrieval"]["route_selected"] == "graph"
    assert result["retrieval"]["route_method"] == "llm"
    assert result["retrieval"]["strategy"] == "graph"
    assert result["is_grounded"] is True


# ------------------------------------------------------------
# 测试 2：自动选择 Hybrid
# ------------------------------------------------------------

def test_auto_selects_hybrid():
    result, context, graph = run_case(
        router_output="hybrid"
    )

    assert graph.calls == []
    assert len(context.queries) == 1

    assert result["retrieval"]["route_selected"] == "hybrid"
    assert result["retrieval"]["route_fallback"] is False
    assert result["is_grounded"] is True


# ------------------------------------------------------------
# 测试 3：自动选择 Graph，但证据不完整，回退 Hybrid
# ------------------------------------------------------------

def test_auto_graph_incomplete_falls_back_to_hybrid():
    result, context, graph = run_case(
        router_output="graph",
        graph_complete=False,
    )

    assert len(graph.calls) == 1
    assert len(context.queries) == 1

    assert result["retrieval"]["route_selected"] == "hybrid"
    assert result["retrieval"]["route_fallback"] is True
    assert result["is_grounded"] is True


# ------------------------------------------------------------
# 测试 4：手动指定 Graph，不允许自动回退
# ------------------------------------------------------------

def test_manual_graph_does_not_fallback():
    result, context, graph = run_case(
        mode="graph",
        graph_complete=False,
        router_output="hybrid",
    )

    assert len(graph.calls) == 1
    assert context.queries == []

    assert "资料不足" in result["answer"]

    assert result["retrieval"]["route_selected"] == "graph"
    assert result["retrieval"]["route_fallback"] is False


# ------------------------------------------------------------
# 测试 5：兼容原来的 use_multi_hop=True 参数
# ------------------------------------------------------------

def test_legacy_use_multi_hop_forces_graph():
    result, context, graph = run_case(
        mode="auto",
        use_multi_hop=True,
        router_output="hybrid",
    )

    assert len(graph.calls) == 1
    assert context.queries == []

    assert result["retrieval"]["route_selected"] == "graph"
    assert result["retrieval"]["route_method"] == "manual"


# ------------------------------------------------------------
# 测试 6：手动指定 Hybrid，不进入 Graph
# ------------------------------------------------------------

def test_manual_hybrid_overrides_auto_llm():
    result, context, graph = run_case(
        mode="hybrid",
        router_output="graph",
    )

    assert graph.calls == []
    assert len(context.queries) == 1

    assert result["retrieval"]["route_selected"] == "hybrid"
    assert result["retrieval"]["route_method"] == "manual"


# ------------------------------------------------------------
# 测试 7：LLM 输出无效时，安全选择 Hybrid
# ------------------------------------------------------------

def test_invalid_router_output_uses_hybrid():
    result, context, graph = run_case(
        router_output="无法判断"
    )

    assert graph.calls == []
    assert len(context.queries) == 1

    assert result["retrieval"]["route_method"] == "fallback"
    assert result["retrieval"]["route_selected"] == "hybrid"


# ------------------------------------------------------------
# 测试 8：Neo4j 未启用，自动使用 Hybrid
# ------------------------------------------------------------

def test_neo4j_disabled_auto_uses_hybrid():
    result, context, graph = run_case(
        graph_enabled=False,
        router_output="graph",
    )

    assert graph.calls == []
    assert len(context.queries) == 1

    assert result["retrieval"]["route_selected"] == "hybrid"
    assert result["retrieval"]["route_method"] == "fallback"


# ------------------------------------------------------------
# 测试 9：没有 Neo4j，却强制 Graph，应报告错误
# ------------------------------------------------------------

def test_force_graph_without_neo4j_raises():
    with pytest.raises(ValueError, match="Neo4j"):
        run_case(
            graph_enabled=False,
            mode="graph",
        )


# ------------------------------------------------------------
# 测试 10：问候请求不应该调用任何检索
# ------------------------------------------------------------

def test_greeting_bypasses_retrieval_router():
    result, context, graph = run_case(
        intent="greeting",
        question="你好",
    )

    assert context.queries == []
    assert graph.calls == []

    assert result["retrieval"]["retrieval_skipped"] is True
    assert "门店知行" in result["answer"]