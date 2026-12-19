import unittest
from types import SimpleNamespace

from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from app.services.multi_query_service import (
    MultiQuerySearchResponse,
)
from app.services.rag_graph import build_rag_graph
from app.services.rag_service import RAGService
from app.services.retrieval_models import HybridSearchResult


class FakeContextService:
    def __init__(self, responses):
        self.responses = responses
        self.queries = []
        self.retrieval_calls = []
        self.multi_query_results_calls = 0

    def build_context_with_sources_detailed(
        self,
        query: str,
        *,
        strategy: str = "hybrid",
        dense_k: int = 10,
        bm25_k: int = 10,
        top_k: int = 3,
        rrf_k: int = 60,
        rerank: bool = True,
    ):
        self.queries.append(query)
        self.retrieval_calls.append({
            "query": query,
            "strategy": strategy,
            "dense_k": dense_k,
            "bm25_k": bm25_k,
            "top_k": top_k,
            "rrf_k": rrf_k,
            "rerank": rerank,
        })
        context, sources = self.responses.get(
            query,
            ("检索资料", [{"source": "test.txt"}]),
        )
        return (
            context,
            sources,
            SimpleNamespace(
                strategy=strategy,
                dense_k=dense_k,
                bm25_k=bm25_k,
                top_k=top_k,
                rrf_k=rrf_k,
                rerank=rerank,
                index_version="test-version",
                cached=False,
            ),
        )

    def build_context_with_sources(
        self,
        query: str,
        **kwargs,
    ):
        context, sources, _ = (
            self.build_context_with_sources_detailed(
                query,
                **kwargs,
            )
        )
        return context, sources

    def build_context(
        self,
        query: str,
        **kwargs,
    ):
        context, _ = self.build_context_with_sources(
            query,
            **kwargs,
        )
        return context

    def build_context_from_results(self, results):
        self.multi_query_results_calls += 1
        return "Multi-Query 有效资料", [{
            "source": "multi.txt",
            "chunk_id": "multi_0",
        }]


class FakeMultiQueryService:
    def __init__(self):
        self.calls = []

    def search(self, question, **kwargs):
        self.calls.append((question, kwargs))
        return MultiQuerySearchResponse(
            results=[
                HybridSearchResult(
                    document=Document(
                        page_content="Multi-Query 有效资料",
                        metadata={
                            "source": "multi.txt",
                            "chunk_id": "multi_0",
                            "document_id": "multi",
                        },
                    ),
                    rrf_score=0.03,
                )
            ],
            queries=[
                question,
                "改写查询一",
                "改写查询二",
            ],
            index_version="v1",
            dense_k=kwargs.get("dense_k", 10),
            bm25_k=kwargs.get("bm25_k", 10),
            rrf_k=kwargs.get("rrf_k", 60),
            candidate_limit=20,
            top_k=3,
            rerank=kwargs.get("rerank", True),
            cached=False,
        )


class ScriptedLLM:
    def __init__(
        self,
        relevance=None,
        grounding=None,
        generated=None,
        rewritten="改写后的查询",
    ):
        self.relevance = iter(relevance or ["相关"])
        self.grounding = iter(grounding or ["通过"])
        self.generated = iter(generated or ["基于资料的答案"])
        self.rewritten = rewritten

    def __call__(self, prompt_value):
        system = prompt_value.to_messages()[0].content

        if "检索质量评估员" in system:
            return next(self.relevance)
        if "查询改写助手" in system:
            return self.rewritten
        if "证据检查员" in system:
            return next(self.grounding)
        if "之前生成的答案没有通过证据检查" in system:
            return "重新生成且严格依据资料的答案"

        return next(self.generated)


def run_graph(
    context_service: FakeContextService,
    llm: ScriptedLLM,
    retrieval_options=None,
    multi_query_service=None,
):
    rag_service = RAGService(
        context_service=context_service,
        llm=RunnableLambda(llm),
    )
    graph = build_rag_graph(
        rag_service=rag_service,
        multi_query_service=multi_query_service,
    )
    initial_state = {
        "question": "原始问题",
        "search_query": "原始问题",
        "retry_count": 0,
        "generation_retry_count": 0,
    }
    initial_state.update(retrieval_options or {})
    return graph.invoke(initial_state)


class RAGGraphBranchTests(unittest.TestCase):
    def test_query_rewrite_execution_path(self):
        """验证 Query Rewrite 的真实节点执行顺序。"""
    
        context = FakeContextService({
            "原始问题": (
                "无关资料",
                [{"source": "old.txt"}],
            ),
            "改写后的查询": (
                "有效资料",
                [{"source": "new.txt"}],
            ),
        })
    
        llm = ScriptedLLM(
            relevance=["不相关", "相关"],
        )
    
        rag_service = RAGService(
            context_service=context,
            llm=RunnableLambda(llm),
        )
    
        graph = build_rag_graph(rag_service=rag_service)
    
        initial_state = {
            "question": "原始问题",
            "search_query": "原始问题",
            "retry_count": 0,
            "generation_retry_count": 0,
        }
    
        # 记录真正执行过的节点
        executed_nodes = []
    
        for update in graph.stream(
            initial_state,
            stream_mode="updates",
        ):
            executed_nodes.extend(update.keys())
    
        expected_nodes = [
            "retrieve",
            "grade_documents",
            "rewrite_query",
            "retrieve",
            "grade_documents",
            "generate",
            "reflect_answer",
        ]
    
        self.assertEqual(executed_nodes, expected_nodes)
        self.assertEqual(
            context.queries,
            ["原始问题", "改写后的查询"],
        )

    def test_relevant_context_generates_grounded_answer(self):
        context = FakeContextService({
            "原始问题": ("有效资料", [{"source": "a.txt"}]),
        })

        result = run_graph(context, ScriptedLLM())

        self.assertEqual(result["answer"], "基于资料的答案")
        self.assertTrue(result["is_relevant"])
        self.assertTrue(result["is_grounded"])
        self.assertEqual(result["sources"], [{"source": "a.txt"}])

    def test_query_is_rewritten_once_when_first_retrieval_is_irrelevant(self):
        context = FakeContextService({
            "原始问题": ("无关资料", [{"source": "old.txt"}]),
            "改写后的查询": ("有效资料", [{"source": "new.txt"}]),
        })

        result = run_graph(
            context,
            ScriptedLLM(relevance=["不相关", "相关"]),
        )

        self.assertEqual(result["retry_count"], 1)
        self.assertEqual(result["search_query"], "改写后的查询")
        self.assertEqual(result["sources"], [{"source": "new.txt"}])
        self.assertEqual(context.queries, ["原始问题", "改写后的查询"])

    def test_rewritten_query_reuses_hybrid_options_for_original_question(self):
        context = FakeContextService({
            "原始问题": ("无关资料", []),
            "改写后的查询": (
                "有效资料",
                [{"source": "new.txt"}],
            ),
        })

        result = run_graph(
            context,
            ScriptedLLM(relevance=["不相关", "相关"]),
            retrieval_options={
                "strategy": "bm25",
                "dense_k": 7,
                "bm25_k": 9,
                "top_k": 2,
                "rrf_k": 30,
                "rerank": False,
            },
        )

        self.assertEqual(result["question"], "原始问题")
        self.assertEqual(result["search_query"], "改写后的查询")
        self.assertEqual(
            context.queries,
            ["原始问题", "改写后的查询"],
        )
        self.assertEqual(
            [
                call["strategy"]
                for call in context.retrieval_calls
            ],
            ["bm25", "bm25"],
        )
        self.assertEqual(
            context.retrieval_calls[1]["dense_k"],
            7,
        )
        self.assertEqual(
            context.retrieval_calls[1]["bm25_k"],
            9,
        )
        self.assertFalse(
            context.retrieval_calls[1]["rerank"]
        )

    def test_multi_query_remediation_after_first_irrelevant_result(self):
        context = FakeContextService({
            "原始问题": ("无关资料", []),
        })
        multi_query = FakeMultiQueryService()

        result = run_graph(
            context,
            ScriptedLLM(relevance=["不相关", "相关"]),
            retrieval_options={
                "use_multi_query": True,
                "dense_k": 10,
                "bm25_k": 10,
                "rrf_k": 60,
                "rerank": False,
            },
            multi_query_service=multi_query,
        )

        self.assertEqual(result["question"], "原始问题")
        self.assertEqual(result["retry_count"], 1)
        self.assertTrue(result["multi_query_used"])
        self.assertEqual(
            result["multi_query_queries"][0],
            "原始问题",
        )
        self.assertEqual(
            [call[0] for call in multi_query.calls],
            ["原始问题"],
        )
        self.assertEqual(
            context.multi_query_results_calls,
            1,
        )
        self.assertTrue(
            result["retrieval"]["multi_query"]
        )

    def test_multi_query_uses_conversation_rewritten_query(self):
        context = FakeContextService({
            "Redis 持久化方案如何选择": ("无关资料", []),
        })
        multi_query = FakeMultiQueryService()
        rag_service = RAGService(
            context_service=context,
            llm=RunnableLambda(
                ScriptedLLM(relevance=["不相关", "相关"])
            ),
        )
        graph = build_rag_graph(
            rag_service=rag_service,
            multi_query_service=multi_query,
        )

        result = graph.invoke({
            "question": "它们应该怎么选择？",
            "search_query": "Redis 持久化方案如何选择",
            "retry_count": 0,
            "generation_retry_count": 0,
            "use_multi_query": True,
            "conversation_context": (
                "用户正在比较 Redis RDB 和 AOF。"
            ),
        })

        self.assertEqual(result["question"], "它们应该怎么选择？")
        self.assertEqual(
            multi_query.calls[0][0],
            "Redis 持久化方案如何选择",
        )
        self.assertEqual(
            result["answer"],
            "基于资料的答案",
        )

    def test_multi_query_shares_existing_retry_limit(self):
        context = FakeContextService({
            "原始问题": ("无关资料", []),
        })
        multi_query = FakeMultiQueryService()

        result = run_graph(
            context,
            ScriptedLLM(relevance=["不相关", "不相关"]),
            retrieval_options={
                "use_multi_query": True,
            },
            multi_query_service=multi_query,
        )

        self.assertEqual(result["retry_count"], 1)
        self.assertIn("资料不足", result["answer"])

    def test_no_answer_after_retrieval_retry_limit(self):
        context = FakeContextService({
            "原始问题": ("无关资料", []),
            "改写后的查询": ("仍无关资料", []),
        })

        result = run_graph(
            context,
            ScriptedLLM(relevance=["不相关", "不相关"]),
        )

        self.assertEqual(result["retry_count"], 1)
        self.assertEqual(result["sources"], [])
        self.assertIn("资料不足", result["answer"])

    def test_ungrounded_answer_is_regenerated_once(self):
        context = FakeContextService({
            "原始问题": ("可验证资料", [{"source": "a.txt"}]),
        })

        result = run_graph(
            context,
            ScriptedLLM(grounding=["不通过", "通过"]),
        )

        self.assertEqual(result["generation_retry_count"], 1)
        self.assertEqual(result["answer"], "重新生成且严格依据资料的答案")
        self.assertTrue(result["is_grounded"])

    def test_second_grounding_failure_rejects_answer(self):
        context = FakeContextService({
            "原始问题": ("可验证资料", [{"source": "a.txt"}]),
        })

        result = run_graph(
            context,
            ScriptedLLM(grounding=["不通过", "不通过"]),
        )

        self.assertEqual(result["generation_retry_count"], 1)
        self.assertFalse(result["is_grounded"])
        self.assertEqual(result["sources"], [])
        self.assertIn("未能通过证据检查", result["answer"])

    def test_regenerate_success_execution_path(self):
        """验证第一次答案检查失败，重新生成后通过。"""
    
        context = FakeContextService({
            "原始问题": (
                "KnowFlow 使用 FAISS 存储向量。",
                [{"source": "a.txt"}],
            ),
        })
    
        llm = ScriptedLLM(
            relevance=["相关"],
            grounding=["不通过", "通过"],
        )
    
        rag_service = RAGService(
            context_service=context,
            llm=RunnableLambda(llm),
        )
    
        graph = build_rag_graph(rag_service=rag_service)
    
        initial_state = {
            "question": "原始问题",
            "search_query": "原始问题",
            "retry_count": 0,
            "generation_retry_count": 0,
        }
    
        executed_nodes = []
        final_state = initial_state.copy()
    
        for update in graph.stream(
            initial_state,
            stream_mode="updates",
        ):
            executed_nodes.extend(update.keys())
    
            for node_update in update.values():
                if node_update:
                    final_state.update(node_update)
    
        expected_nodes = [
            "retrieve",
            "grade_documents",
            "generate",
            "reflect_answer",
            "regenerate",
            "reflect_answer",
        ]
    
        self.assertEqual(executed_nodes, expected_nodes)
    
        self.assertEqual(
            final_state["generation_retry_count"], 1
        )
    
        self.assertTrue(final_state["is_grounded"])
    
        self.assertEqual(
            final_state["answer"],
            "重新生成且严格依据资料的答案",
        )


    def test_regenerate_failure_execution_path(self):
        """验证两次答案检查失败后进入拒答节点。"""
    
        context = FakeContextService({
            "原始问题": (
                "KnowFlow 使用 FAISS 存储向量。",
                [{"source": "a.txt"}],
            ),
        })
    
        llm = ScriptedLLM(
            relevance=["相关"],
            grounding=["不通过", "不通过"],
        )
    
        rag_service = RAGService(
            context_service=context,
            llm=RunnableLambda(llm),
        )
    
        graph = build_rag_graph(rag_service=rag_service)
    
        initial_state = {
            "question": "原始问题",
            "search_query": "原始问题",
            "retry_count": 0,
            "generation_retry_count": 0,
        }
    
        executed_nodes = []
        final_state = initial_state.copy()
    
        for update in graph.stream(
            initial_state,
            stream_mode="updates",
        ):
            executed_nodes.extend(update.keys())
    
            for node_update in update.values():
                if node_update:
                    final_state.update(node_update)
    
        expected_nodes = [
            "retrieve",
            "grade_documents",
            "generate",
            "reflect_answer",
            "regenerate",
            "reflect_answer",
            "reject_answer",
        ]
    
        self.assertEqual(executed_nodes, expected_nodes)
    
        self.assertEqual(
            final_state["generation_retry_count"], 1
        )
    
        self.assertFalse(final_state["is_grounded"])
    
        self.assertEqual(final_state["sources"], [])
    
        self.assertIn(
            "未能通过证据检查",
            final_state["answer"],
        )
