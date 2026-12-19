
"""Neo4j 知识图谱构建与图检索单元测试。"""

from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from app.services.graph_index_service import GraphIndexService
from app.services.graph_retrieval_service import GraphRetrievalService
from tests.fakes import make_scope


GRAPH_SCOPE = make_scope("d1", "d2")


# ============================================================
# 1. 模拟 Neo4j 数据库
# ============================================================

class FakeStore:

    def __init__(self):
        self.written = None
        self.ready = None
        self.calls = []

    def replace_document(
        self,
        doc_id,
        chunks,
        facts,
        *,
        organization_id,
    ):
        """模拟向 Neo4j 写入文档、Chunk 和事实关系。"""
        self.written = (doc_id, chunks, facts)

    def set_ready(self, doc_id, ready):
        """模拟发布图谱。"""
        self.ready = (doc_id, ready)

    def list_predicates(self, limit=100):
        """模拟 Neo4j 返回数据库中已存在的关系谓词。"""
        return [
            "开发方",
            "CTO",
            "毕业于",
            "所在地",
        ][:limit]

    def find_paths(self, keys, **kwargs):
        """模拟 Neo4j 按照查询计划返回图路径。"""

        self.calls.append({
            "keys": keys,
            **kwargs,
        })

        assert keys == ["knowflow"]

        return [
            {
                "hops": 2,
                "match_score": 4,
                "node_names": [
                    "KnowFlow",
                    "星河科技",
                    "张明",
                ],
                "edges": [
                    {
                        "id": "r1",
                        "subject": "KnowFlow",
                        "predicate": "开发方",
                        "object": "星河科技",
                        "chunk_id": "d1_0",
                        "direction": "forward",
                        "document_id": "d1",
                        "organization_id": "org-test",
                    },
                    {
                        "id": "r2",
                        "subject": "星河科技",
                        "predicate": "CTO",
                        "object": "张明",
                        "chunk_id": "d2_0",
                        "direction": "forward",
                        "document_id": "d2",
                        "organization_id": "org-test",
                    },
                ],
            }
        ]

    def get_chunks(self, ids):
        """模拟通过 chunk_id 读取原始文档证据。"""

        rows = {
            "d1_0": {
                "document_id": "d1",
                "organization_id": "org-test",
                "source": "a.txt",
                "page_number": None,
                "text": "KnowFlow 由星河科技开发。",
            },
            "d2_0": {
                "document_id": "d2",
                "organization_id": "org-test",
                "source": "b.txt",
                "page_number": None,
                "text": "星河科技 CTO 是张明。",
            },
        }

        return {
            key: rows[key]
            for key in ids
        }

    def list_predicates_authorized(
        self,
        *,
        organization_id,
        allowed_document_ids,
        limit=100,
    ):
        return self.list_predicates(limit)

    def find_paths_authorized(
        self,
        keys,
        *,
        organization_id,
        allowed_document_ids,
        max_hops,
        limit,
        relation_sequence,
        strict,
    ):
        return self.find_paths(
            keys,
            strict=strict,
            relation_sequence=relation_sequence,
        )

    def get_chunks_authorized(
        self,
        ids,
        *,
        organization_id,
        allowed_document_ids,
    ):
        return self.get_chunks(ids)

    def verify_relation_evidence(self, hop, evidence):
        return True


# ============================================================
# 2. 模拟实体关系抽取服务
# ============================================================

class FakeExtractor:

    def extract(self, text):
        """模拟 LLM 从 Chunk 中抽取实体关系三元组。"""

        return [
            {
                "subject": "KnowFlow",
                "predicate": "开发方",
                "object": "星河科技",
            }
        ]


# ============================================================
# 3. 测试知识图谱入库
# ============================================================

def test_graph_index_keeps_chunk_evidence():

    store = FakeStore()

    indexer = GraphIndexService(
        store,
        FakeExtractor(),
        resolve_document_organization=lambda _document_id: "org-test",
    )

    # 模拟用户上传文档后产生的 Chunk。
    indexer.index_document(
        "d1",
        [
            Document(
                page_content="KnowFlow 由星河科技开发。",
                metadata={
                    "document_id": "d1",
                    "chunk_id": "d1_0",
                    "source": "a.txt",
                    "page_number": None,
                },
            ),
        ],
    )

    # 验证文档 ID。
    assert store.written[0] == "d1"

    # 验证写入的 Chunk。
    assert store.written[1][0]["id"] == "d1_0"

    # 验证抽取的关系保存了原始 Chunk ID。
    assert store.written[2][0]["chunk_id"] == "d1_0"

    # 验证关系主体、谓词与客体。
    assert store.written[2][0]["subject"] == "KnowFlow"
    assert store.written[2][0]["predicate"] == "开发方"
    assert store.written[2][0]["object"] == "星河科技"

    # 模拟图谱发布。
    indexer.publish_document("d1")

    assert store.ready == ("d1", True)


# ============================================================
# 4. 测试图数据库多跳查询
# ============================================================

def test_graph_retrieval_uses_path_and_source_chunks():

    def fake_llm(prompt):
        """根据不同 Prompt 模拟 LLM 输出。"""

        system = prompt.to_messages()[0].content

        # 第一次 LLM 调用：生成图查询计划。
        if "图查询规划器" in system:

            return (
                '{"anchors":["KnowFlow"],'
                '"relations":["开发方","CTO"],'
                '"target_hint":"人"}'
            )

        # 第二次 LLM 调用：验证图路径的原文证据。
        if "图路径证据核验员" in system:

            return (
                '{"complete":true,'
                '"selected_paths":[1]}'
            )

        raise AssertionError(
            "发生了预期之外的 LLM 调用"
        )

    # 创建模拟图数据库。
    store = FakeStore()

    # 初始化图检索服务。
    service = GraphRetrievalService(
        store,
        RunnableLambda(fake_llm),
    )

    # 用户提出一个需要两跳才能回答的问题。
    result = service.search(
        "开发 KnowFlow 的公司的 CTO 是谁？",
        scope=GRAPH_SCOPE,
    )

    # --------------------------------------------------------
    # 验证 1：完整证据链是否通过判断
    # --------------------------------------------------------

    assert result.complete is True

    assert result.retrieval["strategy"] == "graph"

    assert result.retrieval["hop_count"] == 2

    assert result.retrieval["hop_complete"] is True

    # --------------------------------------------------------
    # 验证 2：LLM 是否正确生成图查询计划
    # --------------------------------------------------------

    plan = result.retrieval["graph_query_plan"]

    assert plan["anchors"] == ["knowflow"]

    assert plan["relations"] == [
        "开发方",
        "CTO",
    ]

    assert plan["target_hint"] == "人"

    # --------------------------------------------------------
    # 验证 3：是否使用精确关系匹配
    # --------------------------------------------------------

    assert result.retrieval["graph_match_mode"] == "strict"

    assert len(store.calls) == 1

    assert store.calls[0]["strict"] is True

    assert store.calls[0]["relation_sequence"] == [
        "开发方",
        "CTO",
    ]

    assert store.calls[0]["keys"] == ["knowflow"]

    # --------------------------------------------------------
    # 验证 4：是否找到了正确的图路径
    # --------------------------------------------------------

    assert result.retrieval["graph_path_count"] == 1

    graph_paths = result.retrieval["graph_paths"]

    assert graph_paths[0]["hops"] == 2

    assert graph_paths[0]["node_names"] == [
        "KnowFlow",
        "星河科技",
        "张明",
    ]

    # --------------------------------------------------------
    # 验证 5：能否追溯到原始 Chunk
    # --------------------------------------------------------

    assert {
        source["chunk_id"]
        for source in result.sources
    } == {
        "d1_0",
        "d2_0",
    }

    # --------------------------------------------------------
    # 验证 6：最终上下文是否包含原始证据
    # --------------------------------------------------------

    assert "KnowFlow" in result.context

    assert "星河科技" in result.context

    assert "张明" in result.context

    assert "a.txt" in result.context

    assert "b.txt" in result.context