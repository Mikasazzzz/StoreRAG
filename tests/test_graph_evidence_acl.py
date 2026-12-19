"""GraphRAG 逐跳证据 ACL 测试。

运行：python -m pytest tests/test_graph_evidence_acl.py -v

依赖第八步的 RetrievalScope 和 require_retrieval_scope。
不需要启动 Neo4j、FAISS 或 LLM。
"""

from __future__ import annotations

import pytest

from app.services.retrieval_acl_service import (
    RetrievalAccessDenied,
    RetrievalScope,
)
from app.services.graph_evidence_acl_service import (
    AuthorizedGraphResult,
    GraphACLNotReady,
    GraphEvidence,
    GraphEvidenceACLService,
    GraphHop,
    GraphPath,
    GraphRetrievalACLGateway,
)


def scope(*docs: str, organization_id="org_a"):
    return RetrievalScope(
        actor_id="alice",
        organization_id=organization_id,
        allowed_document_ids=frozenset(docs),
    )


def evidence(
    doc: str,
    text="已经核实的原始证据",
    *,
    org="org_a",
    chunk=None,
):
    return GraphEvidence(
        organization_id=org,
        document_id=doc,
        chunk_id=chunk or f"chunk_{doc}",
        text=text,
    )


def hop(subject, predicate, object_, *items):
    return GraphHop(
        relation_id=f"fact:{subject}:{predicate}:{object_}",
        subject=subject,
        predicate=predicate,
        object=object_,
        evidences=tuple(items),
    )


def two_hops(first, second):
    return GraphPath(
        hops=(
            hop("系统 A", "使用", "Redis", *first),
            hop("Redis", "部署于", "集群 B", *second),
        ),
    )


class RecordingBackend:
    def __init__(self, paths):
        self.paths = list(paths)
        self.calls = []

    def search_authorized_paths(self, **kwargs):
        self.calls.append(kwargs)
        return list(self.paths)


def gateway(
    paths=(),
    *,
    verifier=lambda hop, ev: True,
    backend=None,
):
    backend = backend if backend is not None else RecordingBackend(paths)
    gate = GraphEvidenceACLService(verify_evidence=verifier)
    return GraphRetrievalACLGateway(
        backend=backend,
        evidence_acl=gate,
    ), backend


def test_missing_scope_refused_before_backend():
    gw, backend = gateway([])
    with pytest.raises(RetrievalAccessDenied):
        gw.search(question="系统部署", scope=None)
    assert backend.calls == []


def test_backend_must_support_authorized_query_not_legacy_search():
    class LegacyBackend:
        def search(self, **kwargs):
            raise AssertionError("禁止调用无 ACL 的旧 search()")

    gw = GraphRetrievalACLGateway(
        backend=LegacyBackend(),
        evidence_acl=GraphEvidenceACLService(
            verify_evidence=lambda hop, ev: True
        ),
    )
    with pytest.raises(GraphACLNotReady):
        gw.search(question="系统部署", scope=scope("public"))


def test_without_evidence_verifier_fail_closed():
    backend = RecordingBackend([])
    gw = GraphRetrievalACLGateway(
        backend=backend,
        evidence_acl=GraphEvidenceACLService(
            verify_evidence=None
        ),
    )
    with pytest.raises(GraphACLNotReady):
        gw.search(question="系统部署", scope=scope("public"))
    assert backend.calls == []


def test_empty_acl_never_queries_neo4j():
    gw, backend = gateway([two_hops(
        [evidence("secret")], [evidence("secret")]
    )])
    result = gw.search(question="集群在哪里", scope=scope())
    assert result.context == ""
    assert result.paths == ()
    assert result.complete is False
    assert backend.calls == []


def test_two_authorized_hops_generate_context():
    gw, backend = gateway([two_hops(
        [evidence("public_1", "Redis 是系统组件")],
        [evidence("public_2", "集群 B 的公开部署说明")],
    )])
    result = gw.search(
        question="Redis 部署在哪里",
        scope=scope("public_1", "public_2"),
    )
    assert result.complete is True
    assert len(result.paths) == 1
    assert len(result.sources) == 2
    assert "Redis 是系统组件" in result.context
    assert "集群 B 的公开部署说明" in result.context
    assert backend.calls[0]["allowed_document_ids"] == (
        "public_1",
        "public_2",
    )
    assert backend.calls[0]["organization_id"] == "org_a"


def test_unauthorized_second_hop_drops_entire_path():
    gw, _ = gateway([two_hops(
        [evidence("public", "公开的第一步")],
        [evidence("secret", "秘密集群的位置")],
    )])
    result = gw.search(
        question="集群位置",
        scope=scope("public"),
    )
    assert result.context == ""
    assert result.sources == ()
    assert result.complete is False


def test_mixed_evidence_keeps_only_authorized_chunk():
    gw, _ = gateway([two_hops(
        [
            evidence("private", "严禁泄露的秘密"),
            evidence("public", "公开关系证据", chunk="public_1"),
        ],
        [evidence("public", "公开的部署内容", chunk="public_2")],
    )])
    result = gw.search(
        question="位置",
        scope=scope("public"),
    )
    assert result.complete
    assert "公开关系证据" in result.context
    assert "公开的部署内容" in result.context
    assert "严禁泄露的秘密" not in result.context
    assert {s["document_id"] for s in result.sources} == {"public"}


def test_cross_org_evidence_cannot_support_hop():
    gw, _ = gateway([two_hops(
        [evidence("public", org="org_b")],
        [evidence("public", org="org_a")],
    )])
    result = gw.search(
        question="部署",
        scope=scope("public", organization_id="org_a"),
    )
    assert not result.complete
    assert result.context == ""


def test_unverified_chunk_cannot_support_hop():
    def verifier(hop, ev):
        return ev.chunk_id != "fake_chunk"

    gw, _ = gateway([two_hops(
        [evidence("public", chunk="real_chunk")],
        [evidence("public", chunk="fake_chunk")],
    )], verifier=verifier)
    result = gw.search(question="部署", scope=scope("public"))
    assert not result.complete


def test_verifier_exception_fails_closed():
    def broken(hop, ev):
        raise OSError("源存储不可用")

    gw, _ = gateway([two_hops(
        [evidence("public")],
        [evidence("public")],
    )], verifier=broken)
    with pytest.raises(GraphACLNotReady):
        gw.search(question="部署", scope=scope("public"))


def test_unstructured_old_graph_result_is_refused():
    gw, _ = gateway([
        {"context": "绝不应该信任的旧 GraphRAG 结果"}
    ])
    with pytest.raises(GraphACLNotReady):
        gw.search(question="部署", scope=scope("public"))


def test_hop_with_no_source_drops_path():
    gw, _ = gateway([two_hops(
        [evidence("public")],
        [],
    )])
    result = gw.search(question="部署", scope=scope("public"))
    assert not result.complete


def test_limits_do_not_truncate_path_to_fake_completeness():
    four_hop = GraphPath(
        hops=(
            hop("a", "b", "c", evidence("public")),
            hop("c", "d", "e", evidence("public")),
            hop("e", "f", "g", evidence("public")),
            hop("g", "h", "i", evidence("public")),
        )
    )
    gw, _ = gateway([four_hop])
    result = gw.search(question="部署", scope=scope("public"))
    assert not result.complete


def test_results_only_use_verified_authorized_sources():
    allowed_chunks = {"real_1", "real_2"}

    def verifier(hop, ev):
        return ev.chunk_id in allowed_chunks

    gw, _ = gateway([two_hops(
        [
            evidence("public", chunk="fake_1", text="伪造材料"),
            evidence("public", chunk="real_1", text="真实材料 1"),
        ],
        [evidence("public", chunk="real_2", text="真实材料 2")],
    )], verifier=verifier)
    result = gw.search(question="部署", scope=scope("public"))
    assert result.complete
    assert "伪造材料" not in result.context
    assert {item["chunk_id"] for item in result.sources} == allowed_chunks


def test_duplicate_evidence_is_only_cited_once():
    ev = evidence("public", chunk="shared_chunk")
    gw, _ = gateway([two_hops([ev, ev], [ev])])
    result = gw.search(question="位置", scope=scope("public"))
    assert len(result.sources) == 1
    assert result.sources[0]["chunk_id"] == "shared_chunk"


def test_approved_context_excludes_all_unauthorized_paths():
    path_allowed = GraphPath(hops=(
        hop("A", "属于", "B", evidence("public", "可公开关系")),
    ))
    path_secret = GraphPath(hops=(
        hop("B", "连接", "SECRET NODE", evidence("private", "秘密关系")),
    ))
    gw, _ = gateway([path_allowed, path_secret])
    result = gw.search(question="查关系", scope=scope("public"))
    assert "可公开关系" in result.context
    assert "SECRET NODE" not in result.context
    assert "秘密关系" not in result.context



def test_fake_public_evidence_cannot_support_private_relation():
    """不能把真实公开 Chunk 随意挂到私有关系上来伪造权限。"""

    private_relation_id = "fact:private_deployment"
    path = GraphPath(hops=(
        GraphHop(
            relation_id=private_relation_id,
            subject="内部集群",
            predicate="包含",
            object="SecretInstance",
            evidences=(evidence(
                "public",
                text="这确实是一段公开 Chunk 内容",
            ),),
        ),
    ))

    def verify_relation_to_chunk(hop, ev):
        # 真实业务应从可信图存储/Chunk 存储验证 Fact->Chunk 链路。
        return hop.relation_id != private_relation_id

    gw, _ = gateway([path], verifier=verify_relation_to_chunk)
    result = gw.search(question="集群", scope=scope("public"))
    assert result.context == ""
    assert result.sources == ()
    assert not result.complete


def test_relation_id_is_mandatory():
    path = GraphPath(hops=(
        GraphHop(
            relation_id="",
            subject="A",
            predicate="关联",
            object="B",
            evidences=(evidence("public"),),
        ),
    ))
    gw, _ = gateway([path])
    result = gw.search(question="关系", scope=scope("public"))
    assert result.context == ""
    assert not result.complete
