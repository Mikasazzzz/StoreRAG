"""检查安全 LangGraph 的 Graph 节点、Hybrid ACL 回退及默认拒绝行为。"""

from types import SimpleNamespace

import pytest
from langchain_core.runnables import RunnableLambda

from app.services.retrieval_acl_service import RetrievalScope
from app.services.graph_evidence_acl_service import GraphACLNotReady
from app.services.rag_graph_acl import build_rag_graph


def scope(*doc_ids):
    return RetrievalScope(
        actor_id="alice",
        organization_id="org_a",
        allowed_document_ids=frozenset(doc_ids),
    )


class FakeGraph:
    _knowflow_acl_graph = True

    def __init__(self, complete=False):
        self.complete = complete
        self.calls = []

    def search(self, *, question, scope, max_hops):
        self.calls.append((question, scope, max_hops))
        return SimpleNamespace(
            context="授权的图关系" if self.complete else "",
            sources=[{"document_id": "doc_1"}] if self.complete else [],
            complete=self.complete,
            retrieval={
                "strategy": "graph",
                "top_k": 1 if self.complete else 0,
                "hop_complete": self.complete,
                "cached": False,
            },
        )


class FakeHybrid:
    default_strategy = "hybrid"
    top_k = 3
    rrf_k = 60


class FakeContext:
    hybrid_search_service = FakeHybrid()

    def __init__(self):
        self.scopes = []

    def build_context_with_sources_detailed(self, **kwargs):
        self.scopes.append(kwargs["scope"])
        return (
            "权限内 Hybrid 证据",
            [{"document_id": "doc_1"}],
            SimpleNamespace(
                strategy="hybrid",
                dense_k=3,
                bm25_k=3,
                top_k=3,
                rrf_k=60,
                rerank=False,
                index_version="v1",
                cached=False,
            ),
        )


def build(graph_retriever):
    context = FakeContext()

    def fake_llm(prompt):
        if isinstance(prompt, dict):
            return "相关答案"
        system = prompt.to_messages()[0].content
        if "答案证据检查员" in system:
            return "通过"
        if "检索质量评估员" in system:
            return "相关"
        return "相关答案"

    llm = RunnableLambda(fake_llm)
    service = SimpleNamespace(
        llm=llm,
        chain=llm,
        context_service=context,
    )
    safe = build_rag_graph(
        rag_service=service,
        multi_query_service=None,
        intent_router_service=None,
        graph_retriever=graph_retriever,
    )
    return safe, context


def test_without_verified_graph_graph_mode_is_denied():
    graph, _ = build(graph_retriever=None)
    assert graph._knowflow_graph_acl_enforced is False
    with pytest.raises(GraphACLNotReady):
        graph.invoke({
            "question": "query",
            "retrieval_mode": "graph",
            "retrieval_scope": scope("doc_1"),
        })


def test_legacy_graph_service_is_not_registered():
    unsafe = SimpleNamespace(
        search=lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("不能调用不带 ACL 的图检索")
        ),
    )
    graph, _ = build(unsafe)
    assert "multi_hop_retrieve" not in graph._compiled_graph.nodes
    with pytest.raises(GraphACLNotReady):
        graph.invoke({
            "question": "query",
            "use_multi_hop": True,
            "retrieval_scope": scope("doc_1"),
        })


def test_authorized_graph_mode_propagates_same_scope():
    secure_service = FakeGraph(complete=True)
    graph, _ = build(secure_service)
    assert graph._knowflow_graph_acl_enforced
    actor_scope = scope("doc_1")
    result = graph.invoke({
        "question": "查找关系",
        "retrieval_mode": "graph",
        "retrieval_scope": actor_scope,
        "max_hops": 3,
    })
    assert secure_service.calls == [("查找关系", actor_scope, 3)]
    assert result["multi_hop_complete"] is True
    assert result["sources"][0]["document_id"] == "doc_1"


def test_graph_incomplete_fallback_uses_same_hybrid_acl():
    graph, context = build(FakeGraph(complete=False))
    actor_scope = scope("doc_1")
    result = graph.invoke({
        "question": "查找关系",
        "retrieval_scope": actor_scope,
        "retrieval_mode": "graph",
    })
    assert actor_scope in context.scopes
    assert result["retrieval"]["graph_fallback"] is True
    assert result["sources"] == [{"document_id": "doc_1"}]


def test_automatic_mode_is_conservatively_hybrid():
    secure_service = FakeGraph(complete=True)
    graph, _ = build(secure_service)
    result = graph.invoke({
        "question": "普通问答",
        "retrieval_scope": scope("doc_1"),
        "retrieval_mode": "auto",
    })
    assert secure_service.calls == []
    assert result["retrieval"]["strategy"] == "hybrid"


def test_without_scope_graph_entry_is_denied():
    graph, _ = build(FakeGraph())
    with pytest.raises(PermissionError):
        graph.invoke({"question": "query", "retrieval_mode": "graph"})
