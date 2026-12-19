"""真实 Graph* 服务的 ACL 边界测试，使用 Neo4j/LLM 模拟对象。

在项目中运行：
    python -m pytest tests/test_graph_acl_real_integration.py -v

不需要真实 Neo4j，但使用修改后的业务类与 Cypher 字符串。
"""

from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from app.services.graph_store_service import GraphStoreService
from app.services.graph_index_service import GraphIndexService
from app.services.graph_query_planner_service import (
    GraphQueryPlan,
    GraphQueryPlannerService,
)
from app.services.graph_retrieval_service import GraphRetrievalService
from app.services.retrieval_acl_service import (
    RetrievalScope,
    RetrievalAccessDenied,
)
from app.services.graph_evidence_acl_service import GraphACLNotReady


def scope(*docs, user="alice", org="org_a"):
    return RetrievalScope(
        actor_id=user,
        organization_id=org,
        allowed_document_ids=frozenset(docs),
    )


class FakeRow(dict):
    def data(self):
        return dict(self)


class FakeCursor:
    def __init__(self, rows=()):
        self.rows = [FakeRow(item) for item in rows]

    def __iter__(self):
        return iter(self.rows)

    def single(self):
        return self.rows[0] if self.rows else None

    def consume(self):
        return None


class FakeSession:
    def __init__(self, driver):
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def run(self, cypher, **kwargs):
        self.driver.calls.append((cypher, kwargs))
        return FakeCursor(self.driver.rows)

    def execute_write(self, callback, *args):
        return callback(self, *args)


class FakeDriver:
    def __init__(self, rows=()):
        self.calls = []
        self.rows = rows

    def session(self, *, database):
        return FakeSession(self)

    def verify_connectivity(self):
        return None

    def close(self):
        return None


def graph_store(rows=()):
    instance = GraphStoreService.__new__(GraphStoreService)
    instance.database = "neo4j"
    instance.driver = FakeDriver(rows)
    return instance


def edge(doc, chunk, name="uses", *, org="org_a", relation="fact_1"):
    return {
        "id": relation,
        "document_id": doc,
        "organization_id": org,
        "chunk_id": chunk,
        "subject": "Redis" if relation == "fact_2" else "System A",
        "predicate": name,
        "object": "Cluster B" if relation == "fact_2" else "Redis",
        "direction": "forward",
    }


def path(*edges):
    return {
        "hops": len(edges),
        "match_score": 1,
        "edges": list(edges),
    }


def chunk(doc, chunk_id, *, org="org_a", text="Safe Redis document"):
    return {
        "id": chunk_id,
        "document_id": doc,
        "organization_id": org,
        "source": "arch.pdf",
        "page_number": 1,
        "text": text,
    }


def test_store_requires_server_side_org_and_scope():
    store = graph_store()
    with pytest.raises(PermissionError):
        store.find_paths_authorized(
            ["systema"],
            organization_id="",
            allowed_document_ids=frozenset({"public"}),
        )
    with pytest.raises(PermissionError):
        store.list_predicates_authorized(
            organization_id="org_a",
            allowed_document_ids=["public"],
        )
    assert store.driver.calls == []


def test_store_path_cypher_filters_every_fact_and_chunk():
    store = graph_store()
    store.find_paths_authorized(
        ["systema"],
        organization_id="org_a",
        allowed_document_ids=frozenset({"public"}),
        max_hops=3,
        relation_sequence=["uses"],
        strict=True,
    )
    assert len(store.driver.calls) == 1
    query, parameters = store.driver.calls[0]
    for required in (
        "ALL(",
        "relationships(p)",
        "r.document_id IN $allowed_document_ids",
        "r.organization_id = $organization_id",
        "(d:SourceDoc",
        "-[:HAS_CHUNK]->",
        "d.ready = true",
        "c.document_id = d.id",
        "c.organization_id = $organization_id",
    ):
        # 空白换行不影响实际 Cypher 语义
        assert required in " ".join(query.split()) or required in query
    assert parameters["organization_id"] == "org_a"
    assert parameters["allowed_document_ids"] == ("public",)
    assert "uses" not in query  # 关系名称不能直接拼接到 Cypher
    assert parameters["relations"] == ["uses"]


def test_store_rejects_unscoped_legacy_read_methods():
    store = graph_store()
    for name, kwargs in (
        ("find_paths", {}),
        ("get_chunks", {}),
        ("list_predicates", {}),
    ):
        with pytest.raises(PermissionError):
            getattr(store, name)(**kwargs)


def test_store_predicate_list_is_restricted_to_authorized_facts():
    store = graph_store([{"predicate": "uses"}])
    got = store.list_predicates_authorized(
        organization_id="org_a",
        allowed_document_ids=frozenset({"public"}),
    )
    assert got == ["uses"]
    cypher, args = store.driver.calls[-1]
    assert "r.document_id" in cypher
    assert "r.chunk_id" in cypher
    assert "d.ready = true" in cypher
    assert args["allowed_document_ids"] == ("public",)


def test_store_get_chunks_is_document_and_org_filtered():
    store = graph_store([chunk("public", "chunk_1")])
    got = store.get_chunks_authorized(
        ["chunk_1"],
        organization_id="org_a",
        allowed_document_ids=frozenset({"public"}),
    )
    assert got["chunk_1"]["document_id"] == "public"
    cypher, args = store.driver.calls[-1]
    assert "c.document_id = d.id" in cypher
    assert "d.id IN $allowed_document_ids" in cypher
    assert args["organization_id"] == "org_a"


def test_verifier_requires_exact_relation_to_chunk_source_text():
    store = graph_store([{"verified": True}])
    hop = SimpleNamespace(
        relation_id="fact_1",
        subject="System A",
        predicate="uses",
        object="Redis",
    )
    ev = SimpleNamespace(
        document_id="public",
        organization_id="org_a",
        chunk_id="chunk_1",
        text="Safe Redis document",
    )
    assert store.verify_relation_evidence(hop, ev)
    cypher, args = store.driver.calls[-1]
    for field in ("r.document_id = d.id", "r.chunk_id = c.id", "c.text = $text"):
        assert field in cypher
    assert args["relation_id"] == "fact_1"


def test_graph_index_requires_trusted_document_org():
    class FakeStore:
        def replace_document(self, *args, **kwargs):
            raise AssertionError("不应写入无归属文档")

    indexer = GraphIndexService(
        store=FakeStore(),
        extractor=SimpleNamespace(extract=lambda text: []),
    )
    with pytest.raises(RuntimeError):
        indexer.index_document("public", [])
    indexer.resolve_document_organization = lambda doc: ""
    with pytest.raises(RuntimeError):
        indexer.index_document("public", [])


def test_graph_index_attaches_org_and_provenance():
    calls = []

    class FakeStore:
        def replace_document(self, *args, **kwargs):
            calls.append((args, kwargs))

    indexer = GraphIndexService(
        store=FakeStore(),
        extractor=SimpleNamespace(
            extract=lambda text: [{
                "subject": "System A",
                "predicate": "uses",
                "object": "Redis",
            }]
        ),
        resolve_document_organization=lambda doc: "org_a",
    )
    indexer.index_document(
        "public",
        [SimpleNamespace(
            page_content="System A uses Redis",
            metadata={
                "document_id": "public",
                "chunk_id": "chunk_1",
                "source": "arch.pdf",
            },
        )],
    )
    args, kwargs = calls[0]
    assert args[0] == "public"
    assert args[2][0]["chunk_id"] == "chunk_1"
    assert kwargs["organization_id"] == "org_a"


def test_graph_index_rejects_mismatched_document_chunk():
    indexer = GraphIndexService(
        store=SimpleNamespace(),
        extractor=SimpleNamespace(extract=lambda text: []),
        resolve_document_organization=lambda doc: "org_a",
    )
    with pytest.raises(ValueError):
        indexer.index_document("public", [
            SimpleNamespace(
                page_content="text",
                metadata={"document_id": "private", "chunk_id": "c1"},
            )
        ])


def test_planner_never_reads_global_vocabulary():
    calls = []

    class FakeStore:
        def list_predicates(self, **kwargs):
            raise AssertionError("不能读取全图谓词")

        def list_predicates_authorized(self, **kwargs):
            calls.append(kwargs)
            return ["uses"]

    planner = GraphQueryPlannerService.__new__(GraphQueryPlannerService)
    planner.store = FakeStore()
    planner.chain = SimpleNamespace(
        invoke=lambda data:
            '{"anchors":["System A"],"relations":["uses"],"target_hint":""}'
    )
    plan = planner.plan(
        "System A uses which database?",
        max_hops=2,
        scope=scope("public"),
    )
    assert plan.anchors == ["systema"]
    assert plan.relations == ["uses"]
    assert calls[0]["allowed_document_ids"] == frozenset({"public"})


def test_planner_without_scope_rejects_before_any_llm():
    planner = GraphQueryPlannerService.__new__(GraphQueryPlannerService)
    planner.store = SimpleNamespace()
    planner.chain = SimpleNamespace(
        invoke=lambda **kw: (_ for _ in ()).throw(
            AssertionError("LLM 不得执行")
        )
    )
    with pytest.raises(RetrievalAccessDenied):
        planner.plan("question", max_hops=2)


class FakeSafeGraphStore:
    def __init__(self, paths, chunks, verified=True):
        self.paths = paths
        self.chunks = chunks
        self.verified = verified
        self.find_calls = []
        self.read_calls = []

    def find_paths_authorized(self, keys, **kwargs):
        self.find_calls.append(kwargs)
        return list(self.paths)

    def get_chunks_authorized(self, ids, **kwargs):
        self.read_calls.append(kwargs)
        return dict(self.chunks)

    def list_predicates_authorized(self, **kwargs):
        return ["uses"]

    def verify_relation_evidence(self, hop, ev):
        return self.verified and (
            hop.relation_id, ev.chunk_id
        ) in {
            ("fact_1", "chunk_1"),
            ("fact_2", "chunk_2"),
        }


def make_graph_retriever(paths, chunks, *, verified=True):
    store = FakeSafeGraphStore(paths, chunks, verified=verified)
    retriever = GraphRetrievalService.__new__(GraphRetrievalService)
    retriever.store = store
    retriever.planner = SimpleNamespace(
        plan=lambda question, max_hops, *, scope: GraphQueryPlan(
            anchors=["systema"], relations=["uses"], target_hint=""
        )
    )
    retriever.judge_chain = SimpleNamespace(
        invoke=lambda args:
            '{"complete":true,"selected_paths":[1]}'
    )
    return retriever, store


def test_retrieval_denies_missing_scope_without_plan_or_llm():
    retriever, store = make_graph_retriever([], {})
    with pytest.raises(RetrievalAccessDenied):
        retriever.search("where is Redis?")
    assert store.find_calls == []


def test_retrieval_keeps_only_verified_authorized_two_hop_path():
    retriever, store = make_graph_retriever([
        path(
            edge("public_1", "chunk_1", relation="fact_1"),
            edge("public_2", "chunk_2", relation="fact_2"),
        )
    ], {
        "chunk_1": chunk("public_1", "chunk_1"),
        "chunk_2": chunk("public_2", "chunk_2"),
    })
    result = retriever.search(
        "System A uses what?",
        max_hops=2,
        scope=scope("public_1", "public_2"),
    )
    assert result.complete
    assert "Safe Redis document" in result.context
    assert {source["document_id"] for source in result.sources} == {
        "public_1", "public_2"
    }
    assert all(
        call["allowed_document_ids"]
        == frozenset({"public_1", "public_2"})
        for call in store.find_calls
    )


def test_private_second_hop_drops_entire_chain_before_llm():
    retriever, store = make_graph_retriever([
        path(
            edge("public", "chunk_1", relation="fact_1"),
            edge("private", "chunk_2", relation="fact_2"),
        )
    ], {
        "chunk_1": chunk("public", "chunk_1"),
        "chunk_2": chunk("private", "chunk_2"),
    })
    retriever.judge_chain = SimpleNamespace(
        invoke=lambda args: (_ for _ in ()).throw(
            AssertionError("不能把私密图证据传给 LLM")
        )
    )
    result = retriever.search(
        "where is Redis?", scope=scope("public"), max_hops=2
    )
    assert not result.complete
    assert result.context == ""
    assert result.sources == []


def test_relation_to_chunk_forgery_is_rejected():
    retriever, store = make_graph_retriever([
        path(edge("public", "chunk_1", relation="fact_1")),
    ], {
        "chunk_1": chunk("public", "chunk_1"),
    }, verified=False)
    result = retriever.search(
        "System A uses Redis?", scope=scope("public"), max_hops=2
    )
    assert not result.complete
    assert result.sources == []


def test_graph_retrieval_empty_acl_never_calls_planner():
    retriever, store = make_graph_retriever([], {})
    retriever.planner = SimpleNamespace(
        plan=lambda *a, **kw: (_ for _ in ()).throw(
            AssertionError("不允许向 LLM 暴露全部关系词汇")
        )
    )
    result = retriever.search(
        "Graph question", scope=scope(), max_hops=2
    )
    assert not result.complete
    assert store.find_calls == []
