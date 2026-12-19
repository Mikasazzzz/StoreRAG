"""Basic/Agentic/会话隔离的访问控制单元测试。

运行：
    python -m pytest tests/test_rag_acl_workflow.py -v
"""

from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from app.services.conversation_acl_service import bind_conversation
from app.services.context_service import ContextService
from app.services.rag_graph_acl import (
    ACLGuardedGraph,
    GraphACLNotReady,
)
from app.services.rag_service import RAGService
from app.services.retrieval_acl_service import (
    RetrievalAccessDenied,
    RetrievalScope,
)


def scope(
    *,
    user="user_a",
    org="org_a",
    docs=("document_1",),
):
    return RetrievalScope(
        actor_id=user,
        organization_id=org,
        allowed_document_ids=frozenset(docs),
    )


def make_result(document_id: str):
    return SimpleNamespace(
        document=Document(
            page_content="文档正文",
            metadata={
                "document_id": document_id,
                "chunk_id": document_id + ":1",
                "source": "notes.pdf",
            },
        ),
        dense_score=0.5,
        dense_rank=1,
        bm25_score=None,
        bm25_rank=None,
        rrf_score=0.0,
        rerank_score=None,
    )


def test_conversation_key_is_stable_per_user_org_acl():
    first = bind_conversation(None, scope(), secret="x" * 40)
    again = bind_conversation(
        first.public_id, scope(), secret="x" * 40
    )
    assert first.storage_id == again.storage_id
    assert first.public_id == again.public_id


def test_conversation_key_changes_across_users_and_orgs():
    public_id = "a" * 32
    original = bind_conversation(
        public_id, scope(), secret="x" * 40
    )
    other_user = bind_conversation(
        public_id, scope(user="user_b"), secret="x" * 40
    )
    other_org = bind_conversation(
        public_id, scope(org="org_b"), secret="x" * 40
    )
    assert len({
        original.storage_id,
        other_user.storage_id,
        other_org.storage_id,
    }) == 3


def test_acl_revoke_rotates_conversation_key():
    public_id = "b" * 32
    before = bind_conversation(
        public_id, scope(docs=("document_1", "document_2")),
        secret="x" * 40,
    )
    after = bind_conversation(
        public_id, scope(docs=("document_1",)),
        secret="x" * 40,
    )
    assert before.storage_id != after.storage_id
    assert before.public_id == after.public_id


def test_context_rejects_unlicensed_chunk_even_if_search_returned_it():
    context = ContextService(
        hybrid_search_service=SimpleNamespace()
    )
    with pytest.raises(PermissionError):
        context.build_context_from_results(
            [make_result("secret_document")],
            scope=scope(docs=("public_document",)),
        )


def test_context_accepts_only_authorized_sources():
    context = ContextService(
        hybrid_search_service=SimpleNamespace()
    )
    text, sources = context.build_context_from_results(
        [make_result("document_1")],
        scope=scope(),
    )
    assert "文档正文" in text
    assert sources[0]["document_id"] == "document_1"


def test_context_without_scope_is_denied():
    context = ContextService(
        hybrid_search_service=SimpleNamespace()
    )
    with pytest.raises(RetrievalAccessDenied):
        context.build_context_from_results(
            [make_result("document_1")]
        )


def test_rag_service_denies_missing_scope_before_llm():
    service = RAGService.__new__(RAGService)
    with pytest.raises(RetrievalAccessDenied):
        service.ask_with_sources("公司的利润是多少？")


class FakeCompiledGraph:
    def __init__(self):
        self.calls = []

    def invoke(self, state, *args, **kwargs):
        self.calls.append(state)
        return {"answer": "OK"}


def test_acl_graph_wrapper_rejects_explicit_graph():
    compiled = FakeCompiledGraph()
    protected = ACLGuardedGraph(compiled)
    with pytest.raises(GraphACLNotReady):
        protected.invoke({
            "question": "多跳关系是什么",
            "retrieval_scope": scope(),
            "retrieval_mode": "graph",
        })
    assert compiled.calls == []


def test_acl_graph_wrapper_rejects_missing_scope():
    compiled = FakeCompiledGraph()
    protected = ACLGuardedGraph(compiled)
    with pytest.raises(RetrievalAccessDenied):
        protected.invoke({
            "question": "怎么操作",
            "retrieval_mode": "auto",
        })
    assert compiled.calls == []


def test_acl_graph_wrapper_accepts_auto_in_hybrid_only_mode():
    compiled = FakeCompiledGraph()
    protected = ACLGuardedGraph(compiled)
    result = protected.invoke({
        "question": "怎么操作",
        "retrieval_scope": scope(),
        "retrieval_mode": "auto",
    })
    assert result["answer"] == "OK"
    assert len(compiled.calls) == 1


def test_graph_mode_cannot_be_requested_via_manual_multihop():
    protected = ACLGuardedGraph(FakeCompiledGraph())
    with pytest.raises(GraphACLNotReady):
        protected.invoke({
            "question": "多跳",
            "retrieval_scope": scope(),
            "use_multi_hop": True,
        })



class FakeContextForRAG:
    def __init__(self, context_text):
        self.context_text = context_text
        self.last_scope = None

    def build_context_with_sources_detailed(self, **kwargs):
        self.last_scope = kwargs["scope"]
        retrieval = SimpleNamespace(
            strategy="dense",
            dense_k=2,
            bm25_k=0,
            top_k=2,
            rrf_k=0,
            rerank=False,
            index_version="v1",
            cached=False,
        )
        sources = (
            [{"document_id": "document_1"}]
            if self.context_text
            else []
        )
        return self.context_text, sources, retrieval


class FakeAnswerChain:
    def __init__(self):
        self.calls = []

    def invoke(self, args):
        self.calls.append(args)
        return "根据已授权资料生成的答案"


def test_rag_service_sends_scope_to_context_before_generating():
    service = RAGService.__new__(RAGService)
    service.context_service = FakeContextForRAG("公开的授权文档证据")
    service.chain = FakeAnswerChain()
    auth_scope = scope()

    result = service.ask_with_sources(
        "这份文件讲了什么",
        scope=auth_scope,
    )

    assert service.context_service.last_scope is auth_scope
    assert len(service.chain.calls) == 1
    assert result["sources"] == [{"document_id": "document_1"}]


def test_rag_service_does_not_generate_without_retrieved_evidence():
    service = RAGService.__new__(RAGService)
    service.context_service = FakeContextForRAG("")
    service.chain = FakeAnswerChain()

    result = service.ask_with_sources(
        "这份文件讲了什么",
        scope=scope(docs=()),
    )

    assert service.chain.calls == []
    assert result["sources"] == []



def test_security_graph_builder_never_registers_graph_retrieval(monkeypatch):
    """即使传入 GraphRetriever 和 RetrievalRouter，也不能建 Graph 检索节点。"""

    from app.services import rag_graph_acl as module

    class FakeChain:
        @classmethod
        def from_messages(cls, messages):
            return cls()

        def __or__(self, other):
            return self

        def invoke(self, data):
            return "相关"

    class FakeStateGraph:
        def __init__(self, state_type):
            self.nodes = {}
            self.edges = []
            self.conditional = []

        def add_node(self, name, implementation):
            self.nodes[name] = implementation

        def add_edge(self, source, target):
            self.edges.append((source, target))

        def add_conditional_edges(self, source, resolver, mapping):
            self.conditional.append((source, resolver, mapping))

        def compile(self):
            return self

    monkeypatch.setattr(module, "StateGraph", FakeStateGraph)
    monkeypatch.setattr(module, "ChatPromptTemplate", FakeChain)
    monkeypatch.setattr(module, "StrOutputParser", FakeChain)

    class ForbiddenGraph:
        def search(self, *args, **kwargs):
            raise AssertionError("GraphRAG 不得被执行")

    class FakeHybrid:
        default_strategy = "hybrid"
        top_k = 3
        rrf_k = 60

    class FakeContext:
        hybrid_search_service = FakeHybrid()

        def __init__(self):
            self.scope = None

        def build_context_with_sources_detailed(self, **kwargs):
            self.scope = kwargs["scope"]
            return (
                "授权证据",
                [{"document_id": "document_1"}],
                SimpleNamespace(
                    strategy="hybrid", dense_k=1, bm25_k=1,
                    top_k=1, rrf_k=60, rerank=False,
                    index_version="v1", cached=False,
                ),
            )

    context = FakeContext()
    rag = SimpleNamespace(
        llm=FakeChain(),
        chain=FakeChain(),
        context_service=context,
    )
    secured = module.build_rag_graph(
        rag_service=rag,
        multi_query_service=None,
        intent_router_service=None,
        graph_retriever=ForbiddenGraph(),
        retrieval_router_service=ForbiddenGraph(),
    )

    registered = secured._compiled_graph.nodes
    assert "multi_hop_retrieve" not in registered
    assert "retrieve" in registered

    current_scope = scope()
    state = {
        "question": "制度是什么",
        "retrieval_scope": current_scope,
        "retrieval_mode": "auto",
    }
    result = registered["retrieve"](state)
    assert context.scope is current_scope
    assert result["sources"][0]["document_id"] == "document_1"
