"""Multi-Query 查询生成、全局 RRF 和锁边界测试。"""

import unittest

from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from app.core.index_lock import faiss_index_lock
from app.services.faiss_service import IndexSnapshot
from app.services.hybrid_search_service import (
    HybridRecallResponse,
)
from app.services.multi_query_service import MultiQueryService
from app.services.reranker_service import RerankerService
from app.services.retrieval_models import HybridSearchResult
from tests.fakes import make_scope


QUERY_SCOPE = make_scope("a", "b", "c", "d")


def result(
    chunk_id: str,
    *,
    dense_rank=None,
    bm25_rank=None,
    rrf_score=0.0,
) -> HybridSearchResult:
    return HybridSearchResult(
        document=Document(
            page_content=f"content {chunk_id}",
            metadata={
                "chunk_id": chunk_id,
                "document_id": chunk_id.split("_")[0],
                "source": f"{chunk_id}.txt",
            },
        ),
        dense_score=0.1 if dense_rank else None,
        dense_rank=dense_rank,
        bm25_score=1.0 if bm25_rank else None,
        bm25_rank=bm25_rank,
        rrf_score=rrf_score,
    )


class FakeFAISS:
    def __init__(self, version="v1", documents=()):
        self.version = version
        self.snapshot = IndexSnapshot(version, tuple(documents))

    def get_current_index_version(self):
        return self.version

    def get_index_snapshot(self):
        return self.snapshot


class FakeBM25:
    tokenizer_version = "fake-tokenizer-v1"


class FakeHybridService:
    rerank_enabled = False

    def __init__(self, results_by_query):
        self.faiss_service = FakeFAISS()
        self.bm25_service = FakeBM25()
        self.results_by_query = results_by_query
        self.calls = []
        self.snapshots = []

    def recall_with_snapshot(
        self,
        query,
        snapshot,
        **kwargs,
    ):
        self.calls.append((query, kwargs))
        self.snapshots.append(snapshot)
        return HybridRecallResponse(
            results=self.results_by_query.get(
                query,
                [],
            ),
            index_version=snapshot.version,
        )

    @staticmethod
    def _serialize_results(results):
        return [
            {
                "page_content": item.document.page_content,
                "metadata": item.document.metadata,
                "dense_score": item.dense_score,
                "dense_rank": item.dense_rank,
                "bm25_score": item.bm25_score,
                "bm25_rank": item.bm25_rank,
                "rrf_score": item.rrf_score,
                "rerank_score": item.rerank_score,
            }
            for item in results
        ]

    @staticmethod
    def _deserialize_results(items):
        return [
            HybridSearchResult(
                document=Document(
                    page_content=item["page_content"],
                    metadata=item["metadata"],
                ),
                dense_score=item["dense_score"],
                dense_rank=item["dense_rank"],
                bm25_score=item["bm25_score"],
                bm25_rank=item["bm25_rank"],
                rrf_score=item["rrf_score"],
                rerank_score=item["rerank_score"],
            )
            for item in items
        ]


class FakeReranker:
    cache_signature = "fake-cross-encoder"

    def __init__(self):
        self.queries = []
        self.candidate_counts = []
        self.top_k_values = []

    def rerank(
        self,
        query,
        candidates,
        top_k,
        enabled=True,
    ):
        self.queries.append(query)
        self.candidate_counts.append(len(candidates))
        self.top_k_values.append(top_k)
        return candidates[:top_k]


def make_service(
    llm,
    results_by_query,
    *,
    candidate_limit=20,
):
    hybrid = FakeHybridService(results_by_query)
    reranker = FakeReranker()
    service = MultiQueryService(
        hybrid_search_service=hybrid,
        reranker_service=reranker,
        cache_service=None,
        llm=llm,
        candidate_limit=candidate_limit,
        top_k=3,
    )
    return service, hybrid, reranker


class MultiQueryServiceTests(unittest.TestCase):
    def test_filters_empty_duplicate_and_limits_generated_queries(self):
        llm = RunnableLambda(lambda _: (
            "1. 查询 A\n"
            "查询 A\n"
            "\n"
            "查询 B\n"
            "查询 C\n"
            "查询 D"
        ))
        service, _, _ = make_service(llm, {})

        queries = service.generate_queries("原始问题")

        self.assertEqual(
            queries,
            ["原始问题", "查询 A", "查询 B", "查询 C"],
        )

    def test_global_rrf_dedupes_and_reranks_original_once(self):
        generated = "查询一\n查询二"
        llm = RunnableLambda(lambda _: generated)
        results_by_query = {
            "原始问题": [
                result("a_0", dense_rank=1, rrf_score=0.03),
                result("b_0", dense_rank=2, rrf_score=0.02),
            ],
            "查询一": [
                result("b_0", bm25_rank=1, rrf_score=0.03),
                result("c_0", bm25_rank=2, rrf_score=0.02),
            ],
            "查询二": [
                result("a_0", bm25_rank=1, rrf_score=0.03),
            ],
        }
        service, hybrid, reranker = make_service(
            llm,
            results_by_query,
        )

        response = service.search(
            "原始问题",
            top_k=2,
            scope=QUERY_SCOPE,
        )

        ids = [
            item.document.metadata["chunk_id"]
            for item in response.results
        ]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(reranker.queries, ["原始问题"])
        self.assertEqual(len(reranker.queries), 1)
        self.assertEqual(reranker.top_k_values, [2])
        self.assertLessEqual(len(response.results), 2)
        self.assertEqual(hybrid.calls[0][0], "原始问题")
        self.assertTrue(all(
            snapshot.version == "v1"
            for snapshot in hybrid.snapshots
        ))

    def test_llm_runs_without_faiss_lock(self):
        lock_states = []

        def generate(_):
            lock_states.append(faiss_index_lock._is_owned())
            return "查询一"

        service, _, _ = make_service(
            RunnableLambda(generate),
            {"原始问题": [], "查询一": []},
        )
        service.search("原始问题", scope=QUERY_SCOPE)

        self.assertEqual(lock_states, [False])

    def test_candidate_limit_is_capped_before_single_rerank(self):
        generated = "查询一\n查询二\n查询三"
        llm = RunnableLambda(lambda _: generated)
        results_by_query = {
            "原始问题": [
                result(f"a_{index}", dense_rank=index)
                for index in range(10)
            ],
            "查询一": [
                result(f"b_{index}", bm25_rank=index)
                for index in range(10)
            ],
            "查询二": [
                result(f"c_{index}", dense_rank=index)
                for index in range(10)
            ],
            "查询三": [
                result(f"d_{index}", bm25_rank=index)
                for index in range(10)
            ],
        }
        service, _, reranker = make_service(
            llm,
            results_by_query,
            candidate_limit=50,
        )

        response = service.search("原始问题", scope=QUERY_SCOPE)

        self.assertEqual(service.candidate_limit, 20)
        self.assertEqual(reranker.candidate_counts, [20])
        self.assertLessEqual(len(response.results), 3)

    def test_llm_failure_falls_back_to_original_query(self):
        def fail(_):
            raise RuntimeError("llm failed")

        service, hybrid, _ = make_service(
            RunnableLambda(fail),
            {"原始问题": [result("a_0", dense_rank=1)]},
        )

        with self.assertLogs(
            "app.services.multi_query_service",
            level="WARNING",
        ):
            response = service.search("原始问题", scope=QUERY_SCOPE)

        self.assertEqual(response.queries, ["原始问题"])
        self.assertEqual(
            [call[0] for call in hybrid.calls],
            ["原始问题"],
        )

    def test_without_cross_encoder_uses_global_rrf_top_k(self):
        service = MultiQueryService(
            hybrid_search_service=FakeHybridService({
                "原始问题": [
                    result(f"a_{index}", dense_rank=index + 1)
                    for index in range(5)
                ],
            }),
            reranker_service=RerankerService(enabled=False),
            cache_service=None,
            llm=RunnableLambda(lambda _: ""),
            candidate_limit=20,
            top_k=3,
        )

        response = service.search("原始问题", scope=QUERY_SCOPE)

        self.assertEqual(len(response.results), 3)
        self.assertTrue(all(
            item.rerank_score is None
            for item in response.results
        ))


if __name__ == "__main__":
    unittest.main()
