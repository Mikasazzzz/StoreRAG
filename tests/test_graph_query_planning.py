
"""无需真实 Neo4j 的查询规划与多跳选择单元测试。"""

from langchain_core.runnables import RunnableLambda

from app.services.graph_retrieval_service import (
    GraphRetrievalService,
)
from tests.fakes import make_scope


GRAPH_SCOPE = make_scope("d1", "d2", "d3")


class FakeStore:

    def __init__(self, strict_has_path=True):
        self.strict_has_path = strict_has_path
        self.calls = []

    def list_predicates(self, limit=100):
        return [
            "开发方",
            "CTO",
            "毕业于",
            "所在地",
        ]

    def find_paths(self, seed_keys, **kwargs):
        self.calls.append((seed_keys, kwargs))

        path = {
            "hops": 3,
            "node_names": [
                "KnowFlow",
                "星河科技",
                "张明",
                "清华大学",
            ],
            "match_score": 6,
            "edges": [
                {
                    "id": "r1",
                    "subject": "KnowFlow",
                    "predicate": "开发方",
                    "object": "星河科技",
                    "chunk_id": "a",
                    "direction": "forward",
                    "document_id": "d1",
                    "organization_id": "org-test",
                },
                {
                    "id": "r2",
                    "subject": "星河科技",
                    "predicate": "CTO",
                    "object": "张明",
                    "chunk_id": "b",
                    "direction": "forward",
                    "document_id": "d2",
                    "organization_id": "org-test",
                },
                {
                    "id": "r3",
                    "subject": "张明",
                    "predicate": "毕业于",
                    "object": "清华大学",
                    "chunk_id": "c",
                    "direction": "forward",
                    "document_id": "d3",
                    "organization_id": "org-test",
                },
            ],
        }

        if kwargs["strict"] and not self.strict_has_path:
            return []

        return [path]

    def get_chunks(self, ids):
        data = {
            "a": {
                "document_id": "d1",
                "organization_id": "org-test",
                "text": "KnowFlow由星河科技开发。",
                "source": "a.txt",
                "page_number": 1,
            },
            "b": {
                "document_id": "d2",
                "organization_id": "org-test",
                "text": "星河科技CTO是张明。",
                "source": "b.txt",
                "page_number": 1,
            },
            "c": {
                "document_id": "d3",
                "organization_id": "org-test",
                "text": "张明毕业于清华大学。",
                "source": "c.txt",
                "page_number": 1,
            },
        }
        return {i: data[i] for i in ids}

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
        seed_keys,
        *,
        organization_id,
        allowed_document_ids,
        max_hops,
        limit,
        relation_sequence,
        strict,
    ):
        return self.find_paths(
            seed_keys,
            strict=strict,
            max_hops=max_hops,
            limit=limit,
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


def make_llm(judge_json):

    def reply(prompt):
        system = prompt.to_messages()[0].content

        if "图查询规划器" in system:
            return (
                '{"anchors":["KnowFlow"],'
                '"relations":["开发方","CTO","毕业于"],'
                '"target_hint":"大学"}'
            )

        if "图路径证据核验员" in system:
            return judge_json

        raise AssertionError(
            "Unexpected LLM invocation"
        )

    return RunnableLambda(reply)


def test_relation_sequence_guides_neo4j():
    store = FakeStore()

    service = GraphRetrievalService(
        store,
        make_llm(
            '{"complete":true,"selected_paths":[1]}'
        ),
    )

    result = service.search(
        "开发 KnowFlow 的公司的 CTO 毕业于哪所大学？",
        scope=GRAPH_SCOPE,
    )

    assert result.complete is True
    assert result.retrieval["graph_match_mode"] == "strict"
    assert result.retrieval["hop_count"] == 3

    assert result.retrieval["graph_query_plan"]["relations"] == [
        "开发方",
        "CTO",
        "毕业于",
    ]

    assert store.calls[0][1]["strict"] is True

    assert "清华大学" in result.context
    assert len(result.sources) == 3


def test_no_strict_path_triggers_limited_fallback():
    store = FakeStore(strict_has_path=False)

    service = GraphRetrievalService(
        store,
        make_llm(
            '{"complete":false,"selected_paths":[]}'
        ),
    )

    result = service.search(
        "开发 KnowFlow 的公司的 CTO 毕业于哪所大学？",
        scope=GRAPH_SCOPE,
    )

    assert result.complete is False
    assert result.sources == []

    assert [
        c[1]["strict"] for c in store.calls
    ] == [True, False]

    assert result.retrieval["graph_match_mode"] == "fallback"
    assert result.retrieval["graph_candidate_count"] == 1
    assert result.retrieval["graph_path_count"] == 0


def test_invalid_judge_path_number_is_rejected():
    store = FakeStore()

    service = GraphRetrievalService(
        store,
        make_llm(
            '{"complete":true,"selected_paths":[99]}'
        ),
    )

    result = service.search(
        "开发 KnowFlow 的公司的 CTO 毕业于哪所大学？",
        scope=GRAPH_SCOPE,
    )

    assert result.complete is False
    assert result.context == ""