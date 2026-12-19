"""多跳检索功能测试。"""

import unittest
from types import SimpleNamespace

from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from app.services.context_service import ContextService
from app.services.multi_hop_service import MultiHopSearchService
from app.services.rag_graph import build_rag_graph
from app.services.rag_service import RAGService
from app.services.retrieval_models import HybridSearchResult
from tests.fakes import make_scope


HOP_SCOPE = make_scope("a", "b")


class FakeHybridSearch:

    def __init__(self, index):
        self.index = index
        self.queries = []

    def search(self, query, **kwargs):
        self.queries.append(query)

        results = []

        for chunk_id, content in self.index.get(query, []):
            results.append(
                HybridSearchResult(
                    document=Document(
                        page_content=content,
                        metadata={
                            "chunk_id": chunk_id,
                            "document_id": chunk_id.split("_")[0],
                            "source": f"{chunk_id}.txt",
                            "page_number": 1,
                        },
                    ),
                )
            )

        return SimpleNamespace(
            results=results,
            index_version="v1",
            strategy=kwargs.get("strategy") or "hybrid",
            dense_k=kwargs.get("dense_k", 10),
            bm25_k=kwargs.get("bm25_k", 10),
            top_k=kwargs.get("top_k", 3),
            rrf_k=kwargs.get("rrf_k", 60),
            rerank=bool(kwargs.get("rerank")),
            cached=False,
        )


class ScriptedHopLLM:

    def __init__(self, first, decisions):
        self.first = first
        self.decisions = iter(decisions)

    def __call__(self, prompt):
        system = prompt.to_messages()[0].content

        if "多跳检索起点规划器" in system:
            return self.first

        if "多跳证据判断器" in system:
            return next(self.decisions)

        raise AssertionError("出现了意料之外的 LLM 调用")


def make_service(index, decisions):

    hybrid = FakeHybridSearch(index)

    service = MultiHopSearchService(
        context_service=ContextService(hybrid),
        llm=RunnableLambda(
            ScriptedHopLLM(
                "KnowFlow 由哪个公司开发",
                decisions,
            )
        ),
    )

    return service, hybrid


class MultiHopTests(unittest.TestCase):

    def test_second_hop_depends_on_first_hop_evidence(self):

        service, hybrid = make_service(
            {
                "KnowFlow 由哪个公司开发": [
                    ("a_1", "KnowFlow 由星河科技公司开发。"),
                ],
                "星河科技公司的 CTO 是谁": [
                    ("b_1", "星河科技公司的 CTO 是张明。"),
                ],
            },
            [
                '{"enough":false,"next_query":"星河科技公司的 CTO 是谁","anchor":"星河科技"}',
                '{"enough":true,"next_query":""}',
            ],
        )

        result = service.search(
            "开发 KnowFlow 的公司的 CTO 是谁？",
            scope=HOP_SCOPE,
        )

        self.assertTrue(result.complete)

        self.assertEqual(
            hybrid.queries,
            [
                "KnowFlow 由哪个公司开发",
                "星河科技公司的 CTO 是谁",
            ],
        )

        self.assertEqual(result.retrieval["hop_count"], 2)
        self.assertEqual(len(result.sources), 2)

        self.assertEqual(result.sources[0]["hops"], [1])
        self.assertEqual(result.sources[1]["hops"], [2])

        self.assertIn("星河科技", result.context)
        self.assertIn("张明", result.context)

    def test_hallucinated_anchor_is_rejected(self):

        service, hybrid = make_service(
            {
                "KnowFlow 由哪个公司开发": [
                    ("a_1", "KnowFlow 由星河科技公司开发。"),
                ],
            },
            [
                '{"enough":false,"next_query":"月球集团 CTO 是谁","anchor":"月球集团"}',
            ],
        )

        result = service.search(
            "开发 KnowFlow 的公司的 CTO 是谁？",
            scope=HOP_SCOPE,
        )

        self.assertFalse(result.complete)
        self.assertEqual(len(hybrid.queries), 1)
        self.assertEqual(result.retrieval["hop_count"], 1)

    def test_duplicate_chunks_are_merged(self):

        service, _ = make_service(
            {
                "KnowFlow 由哪个公司开发": [
                    ("a_1", "KnowFlow 由星河科技公司开发。"),
                ],
                "星河科技公司的 CTO 是谁": [
                    ("a_1", "KnowFlow 由星河科技公司开发。"),
                    ("b_1", "星河科技公司的 CTO 是张明。"),
                ],
            },
            [
                '{"enough":false,"next_query":"星河科技公司的 CTO 是谁","anchor":"星河科技"}',
                '{"enough":true,"next_query":""}',
            ],
        )

        result = service.search(
            "开发 KnowFlow 的公司的 CTO 是谁？",
            scope=HOP_SCOPE,
        )

        self.assertEqual(len(result.sources), 2)
        self.assertEqual(result.sources[0]["hops"], [1, 2])


class GraphIntegrationTests(unittest.TestCase):

    def test_multi_hop_enters_existing_generation_flow(self):

        class FakeMultiHop:

            def search(self, **kwargs):
                return SimpleNamespace(
                    context=(
                        "KnowFlow 由星河科技开发。"
                        "星河科技的 CTO 是张明。"
                    ),
                    sources=[
                        {"source": "a.txt"},
                        {"source": "b.txt"},
                    ],
                    queries=[
                        "KnowFlow 开发公司",
                        "星河科技 CTO",
                    ],
                    complete=True,
                    retrieval={
                        "strategy": "hybrid",
                        "dense_k": 10,
                        "bm25_k": 10,
                        "top_k": 3,
                        "rrf_k": 60,
                        "rerank": False,
                        "index_version": "v1",
                        "cached": False,
                        "multi_hop": True,
                        "hop_count": 2,
                        "hop_queries": [
                            "KnowFlow 开发公司",
                            "星河科技 CTO",
                        ],
                        "hop_complete": True,
                    },
                )

        class FakeContext:

            def build_context_with_sources_detailed(
                self, **kwargs
            ):
                raise AssertionError(
                    "多跳不应进入普通单次检索"
                )

        def answer_llm(prompt):
            system = prompt.to_messages()[0].content

            if "检索质量评估员" in system:
                return "相关"

            if "证据检查员" in system:
                return "通过"

            return "张明"

        class FakeRouter:

            def route(self, query):
                return SimpleNamespace(
                    intent="knowledge_query",
                    method="rule",
                    reason="test",
                )

        rag_service = RAGService(
            context_service=FakeContext(),
            llm=RunnableLambda(answer_llm),
        )

        graph = build_rag_graph(
            rag_service=rag_service,
            graph_retriever=FakeMultiHop(),
            intent_router_service=FakeRouter(),
        )

        result = graph.invoke({
            "question": "开发 KnowFlow 的公司的 CTO 是谁？",
            "search_query": "开发 KnowFlow 的公司的 CTO 是谁？",
            "use_multi_hop": True,
            "max_hops": 3,
        })

        self.assertEqual(result["answer"], "张明")
        self.assertTrue(result["is_grounded"])
        self.assertTrue(result["multi_hop_complete"])
        self.assertEqual(
            result["retrieval"]["hop_count"], 2
        )


if __name__ == "__main__":
    unittest.main()