"""KnowFlow GraphRAG 图证据 ACL 安全边界。

重要：
1. 该模块不猜测 Neo4j 的节点/关系类型。
2. Neo4j 查询必须在数据库内按组织、授权文档与每条边的证据过滤。
3. 本模块是第二道防线，检查每一跳的授权证据后才构造 LLM 上下文。
4. 证据验证器必须核实真实的 document_id -> chunk_id -> 原始来源关系；
   不能只因为 Graph 结果声称了一个授权文档 ID 就相信它。
5. 目前不修改 LangGraph 的 graph 禁用保护；完成真实适配及测试前不得开放。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol, Sequence

from app.services.retrieval_acl_service import (
    RetrievalScope,
    require_retrieval_scope,
)


class GraphACLNotReady(RuntimeError):
    """Graph 检索缺少可信后端、来源验证或返回了不完整证据。"""


@dataclass(frozen=True, slots=True)
class GraphEvidence:
    """某条图关系所引用的、可从源文档复核的 Chunk。"""

    organization_id: str
    document_id: str
    chunk_id: str
    text: str


@dataclass(frozen=True, slots=True)
class GraphHop:
    """一跳关系及其来源。relation_id 是持久化关系/Fact 的可信标识。"""

    relation_id: str
    subject: str
    predicate: str
    object: str
    evidences: tuple[GraphEvidence, ...]
    direction: str = "forward"


@dataclass(frozen=True, slots=True)
class GraphPath:
    """一条多跳链，每一跳都必须有至少一项有效授权证据。"""

    hops: tuple[GraphHop, ...]


@dataclass(frozen=True, slots=True)
class AuthorizedGraphResult:
    """唯一允许传入 LLM 的图上下文与来源。"""

    context: str
    sources: tuple[dict[str, str], ...]
    paths: tuple[GraphPath, ...]
    complete: bool


class AuthorizedGraphBackend(Protocol):
    """需要依据实际 GraphStore/GraphRetrieval 源码实现的适配器。

    search_authorized_paths 必须在 Cypher 查询时按每一跳的来源文档
    进行权限限制；不能先无权限检索再把原始结果交给 LLM。
    """

    def search_authorized_paths(
        self,
        *,
        question: str,
        organization_id: str,
        allowed_document_ids: tuple[str, ...],
        max_hops: int,
    ) -> Sequence[GraphPath]: ...


# 必须验证：具体的 relation_id 由该 Chunk 支撑、Chunk 真正属于文档，
# 文档处于指定组织、引用文本确实来自原始 Chunk。
# 仅验证“document_id 存在”不足以防止给私有关系伪造公开证据。
EvidenceVerifier = Callable[[GraphHop, GraphEvidence], bool]


class GraphEvidenceACLService:
    """逐跳证据验证和安全上下文格式化；缺少证据即丢弃整条路径。"""

    def __init__(
        self,
        *,
        verify_evidence: EvidenceVerifier | None,
        max_paths: int = 8,
        max_hops: int = 3,
        max_evidence_per_hop: int = 3,
        max_evidence_chars: int = 2000,
    ) -> None:
        if min(
            max_paths, max_hops, max_evidence_per_hop, max_evidence_chars
        ) < 1:
            raise ValueError("Graph ACL 输出上限必须为正数")

        self.verify_evidence = verify_evidence
        self.max_paths = max_paths
        self.max_hops = max_hops
        self.max_evidence_per_hop = max_evidence_per_hop
        self.max_evidence_chars = max_evidence_chars

    def authorize_paths(
        self,
        paths: Sequence[GraphPath],
        *,
        scope: RetrievalScope,
    ) -> AuthorizedGraphResult:
        allowed_ids = require_retrieval_scope(scope)
        if self.verify_evidence is None:
            raise GraphACLNotReady(
                "尚未配置真实 Doc/Chunk 来源验证器，禁止 Graph 查询"
            )
        if not isinstance(paths, (tuple, list)):
            raise GraphACLNotReady("图检索必须返回结构化 GraphPath 序列")

        safe_paths: list[GraphPath] = []
        for path in paths:
            if not isinstance(path, GraphPath):
                raise GraphACLNotReady("图检索结果缺少逐跳来源结构")
            if not path.hops or len(path.hops) > self.max_hops:
                # 不能靠裁剪路径假装多跳证据完整。
                continue

            safe_hops: list[GraphHop] = []
            for hop in path.hops:
                if not isinstance(hop, GraphHop):
                    raise GraphACLNotReady("图关系缺少结构化证据")
                if not (
                    isinstance(hop.relation_id, str)
                    and hop.relation_id.strip()
                    and isinstance(hop.subject, str) and hop.subject.strip()
                    and isinstance(hop.predicate, str) and hop.predicate.strip()
                    and isinstance(hop.object, str) and hop.object.strip()
                    and isinstance(hop.evidences, tuple)
                    and hop.direction in ("forward", "reverse")
                ):
                    # 无法证明关系及来源时，丢弃整条路径。
                    safe_hops = []
                    break

                safe_evidence: list[GraphEvidence] = []
                seen_chunks: set[tuple[str, str]] = set()
                for ev in hop.evidences:
                    if not isinstance(ev, GraphEvidence):
                        raise GraphACLNotReady("来源数据不是可信的 GraphEvidence")
                    if (
                        not isinstance(ev.organization_id, str)
                        or ev.organization_id != scope.organization_id
                        or not isinstance(ev.document_id, str)
                        or ev.document_id not in allowed_ids
                        or not isinstance(ev.chunk_id, str)
                        or not ev.chunk_id.strip()
                        or not isinstance(ev.text, str)
                        or not ev.text.strip()
                    ):
                        continue

                    # 不允许 Graph 数据库凭一串自称的 document_id 授权自己。
                    try:
                        verified = self.verify_evidence(hop, ev) is True
                    except Exception as exc:
                        raise GraphACLNotReady(
                            "证据来源验证失败，拒绝本次 Graph 检索"
                        ) from exc

                    if not verified:
                        continue

                    chunk_key = (ev.document_id, ev.chunk_id)
                    if chunk_key in seen_chunks:
                        continue
                    seen_chunks.add(chunk_key)
                    safe_evidence.append(
                        GraphEvidence(
                            organization_id=ev.organization_id,
                            document_id=ev.document_id,
                            chunk_id=ev.chunk_id,
                            text=ev.text[: self.max_evidence_chars],
                        )
                    )
                    if len(safe_evidence) >= self.max_evidence_per_hop:
                        break

                if not safe_evidence:
                    # 某一步没有可信的授权来源，整条多跳推理链不得返回。
                    safe_hops = []
                    break

                safe_hops.append(
                    GraphHop(
                        relation_id=hop.relation_id,
                        subject=hop.subject,
                        predicate=hop.predicate,
                        object=hop.object,
                        evidences=tuple(safe_evidence),
                        direction=hop.direction,
                    )
                )

            if len(safe_hops) == len(path.hops):
                safe_paths.append(GraphPath(hops=tuple(safe_hops)))

            if len(safe_paths) >= self.max_paths:
                break

        # 这里只渲染通过逐跳验证的路径；原始图结果绝不拼入 context。
        context_parts: list[str] = []
        sources: list[dict[str, str]] = []
        source_keys: set[tuple[str, str]] = set()

        for path_index, path in enumerate(safe_paths, start=1):
            context_parts.append(f"路径 {path_index}：")
            for hop_index, hop in enumerate(path.hops, start=1):
                context_parts.append(
                    f"  第 {hop_index} 跳："
                    f"{hop.subject} --{hop.predicate}--> {hop.object}"
                    f"（遍历方向：{hop.direction}）"
                )
                for ev in hop.evidences:
                    context_parts.append(
                        f"    证据（文档 {ev.document_id}，"
                        f"Chunk {ev.chunk_id}）：{ev.text}"
                    )
                    key = (ev.document_id, ev.chunk_id)
                    if key not in source_keys:
                        source_keys.add(key)
                        sources.append({
                            "document_id": ev.document_id,
                            "chunk_id": ev.chunk_id,
                            "organization_id": ev.organization_id,
                        })

        return AuthorizedGraphResult(
            context="\n".join(context_parts),
            sources=tuple(sources),
            paths=tuple(safe_paths),
            complete=bool(safe_paths),
        )


class GraphRetrievalACLGateway:
    """GraphRAG 的唯一受控查询入口。

    真实 GraphRetrievalService 尚未接入 search_authorized_paths()
    时，此网关会默认拒绝，绝不降级调用不带 ACL 的 search()。
    """

    def __init__(
        self,
        *,
        backend: AuthorizedGraphBackend | None,
        evidence_acl: GraphEvidenceACLService,
    ) -> None:
        self.backend = backend
        self.evidence_acl = evidence_acl

    def search(
        self,
        *,
        question: str,
        scope: RetrievalScope,
        max_hops: int = 3,
    ) -> AuthorizedGraphResult:
        allowed_ids = require_retrieval_scope(scope)
        if max_hops < 1 or max_hops > self.evidence_acl.max_hops:
            raise ValueError("Graph 检索跳数超出允许范围")
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Graph 检索问题不能为空")
        if self.evidence_acl.verify_evidence is None:
            raise GraphACLNotReady("尚未配置可信来源验证器")
        if self.backend is None:
            raise GraphACLNotReady("尚未装配具备 ACL 的 Neo4j 查询后端")

        method = getattr(self.backend, "search_authorized_paths", None)
        if not callable(method):
            raise GraphACLNotReady(
                "现有 GraphRetrievalService 不支持安全逐跳查询，"
                "不能调用旧 search() 绕过 ACL"
            )

        if not allowed_ids:
            return AuthorizedGraphResult(
                context="", sources=(), paths=(), complete=False
            )

        raw_paths = method(
            question=question,
            organization_id=scope.organization_id,
            allowed_document_ids=tuple(sorted(allowed_ids)),
            max_hops=max_hops,
        )
        return self.evidence_acl.authorize_paths(
            raw_paths,
            scope=scope,
        )
