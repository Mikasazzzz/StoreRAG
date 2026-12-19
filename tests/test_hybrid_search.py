"""BM25、RRF、HybridSearchService 和 CrossEncoder 接口测试。"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from langchain_core.documents import Document

from app.core.index_lock import faiss_index_lock
from app.services.bm25_service import BM25Result, BM25Service
from app.services.cache_service import CacheService
from app.services.faiss_service import (
    FAISSService,
    IndexSnapshot,
)
from app.services.hybrid_search_service import HybridSearchService
from app.services.query_utils import tokenize_text
from app.services.reranker_service import (
    RerankerService,
    RerankerUnavailableError,
)
from app.services.retrieval_models import HybridSearchResult
from tests.test_cache_service import FakeRedis
from tests.fakes import (
    FakeEmbeddingService,
    make_scope,
)
from tests.test_ingestion_and_index import make_chunks


SEARCH_SCOPE = make_scope("a", "b", "c")


def make_document(chunk_id: str, content: str) -> Document:
    return Document(
        page_content=content,
        metadata={
            "chunk_id": chunk_id,
            "document_id": chunk_id.split("_")[0],
            "source": f"{chunk_id}.txt",
            "page_number": 1,
        },
    )


class BM25ServiceTests(unittest.TestCase):
    def test_full_snapshot_search_and_technical_tokens(self):
        service = BM25Service()
        documents = (
            make_document("a_0", "Redis RDB 快照持久化"),
            make_document(
                "b_0",
                "AOF everysec 写操作 ERR_500 HTTP_500",
            ),
            make_document("c_0", "Kafka consumer group"),
        )
        snapshot = IndexSnapshot(
            version="v1",
            documents=documents,
        )

        results = service.search(
            "AOF everysec ERR_500",
            snapshot,
            k=2,
        )

        self.assertEqual(
            results[0].document.metadata["chunk_id"],
            "b_0",
        )
        technical_tokens = tokenize_text(
            "ERR_403 HTTP_500 redis-py v1.2.3"
        )
        self.assertIn("err_403", technical_tokens)
        self.assertIn("http_500", technical_tokens)
        self.assertIn("redis-py", technical_tokens)
        self.assertIn("v1.2.3", technical_tokens)

    def test_empty_and_no_match_queries(self):
        service = BM25Service()
        snapshot = IndexSnapshot(
            version="v1",
            documents=(
                make_document("a_0", "Redis RDB"),
            ),
        )

        self.assertEqual(service.search("", snapshot), [])
        self.assertEqual(
            service.search("Kafka", snapshot),
            [],
        )
        self.assertEqual(
            service.search(
                "Redis",
                IndexSnapshot(None, ()),
            ),
            [],
        )

    def test_rebuilds_when_index_version_changes(self):
        service = BM25Service()
        first = IndexSnapshot(
            "v1",
            (make_document("a_0", "Redis RDB"),),
        )
        second = IndexSnapshot(
            "v2",
            (make_document("b_0", "Kafka consumer"),),
        )

        self.assertTrue(service.search("Redis", first))
        self.assertEqual(service.search("Redis", second), [])
        self.assertTrue(service.search("Kafka", second))


class FAISSIndexSnapshotTests(unittest.TestCase):
    def test_legacy_index_version_changes_with_file_signature(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            index_dir = Path(temp_dir)
            writer = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
            writer.build_index(make_chunks("legacy", 1))
            writer.save_index()

            active_dir = writer._get_active_index_dir()
            for filename in ("index.faiss", "index.pkl"):
                shutil.copy2(
                    active_dir / filename,
                    index_dir / filename,
                )
            (index_dir / "CURRENT").unlink()

            reader = FAISSService(
                index_dir=index_dir,
                embedding_service=FakeEmbeddingService(),
            )
            first_version = reader.get_current_index_version()
            snapshot = reader.get_index_snapshot()

            self.assertTrue(
                first_version.startswith("legacy:")
            )
            self.assertEqual(snapshot.version, first_version)
            self.assertEqual(len(snapshot.documents), 1)

            snapshot.documents[0].metadata["tampered"] = True
            fresh_snapshot = reader.get_index_snapshot()
            self.assertNotIn(
                "tampered",
                fresh_snapshot.documents[0].metadata,
            )

            faiss_path = index_dir / "index.faiss"
            stat = faiss_path.stat()
            os.utime(
                faiss_path,
                ns=(
                    stat.st_atime_ns,
                    stat.st_mtime_ns + 1_000_000,
                ),
            )

            self.assertNotEqual(
                reader.get_current_index_version(),
                first_version,
            )


class FakeFAISS:
    def __init__(self, documents):
        self.documents = documents
        self.calls = 0
        self.snapshot_calls = 0
        self.version = "v1"

    def get_index_snapshot(self):
        self.snapshot_calls += 1
        return IndexSnapshot(self.version, self.documents)

    def get_current_index_version(self):
        return self.version

    def search(self, query, k):
        self.calls += 1
        return [
            (self.documents[0], 0.1),
            (self.documents[1], 0.2),
        ][:k]

    def search_authorized(self, query, k, *, allowed_document_ids):
        self.calls += 1
        candidates = [
            (self.documents[0], 0.1),
            (self.documents[1], 0.2),
        ]
        candidates = [
            (document, score)
            for document, score in candidates
            if str(
                document.metadata.get("document_id") or ""
            ) in allowed_document_ids
        ]
        return candidates[:k]


class FakeBM25:
    tokenizer_version = "test-tokenizer-v1"
    index_version = "v1"

    def __init__(self, documents):
        self.documents = documents
        self.calls = 0

    def search(self, query, snapshot, k):
        self.calls += 1
        return [
            BM25Result(self.documents[2], 4.0, 1),
            BM25Result(self.documents[1], 3.0, 2),
        ][:k]

    def search_authorized(
        self,
        query,
        snapshot,
        k,
        *,
        allowed_document_ids,
    ):
        self.calls += 1
        candidates = [
            BM25Result(self.documents[2], 4.0, 1),
            BM25Result(self.documents[1], 3.0, 2),
        ]
        return [
            item
            for item in candidates
            if str(
                item.document.metadata.get("document_id") or ""
            ) in allowed_document_ids
        ][:k]


class HybridSearchServiceTests(unittest.TestCase):
    def build_service(self):
        documents = (
            make_document("a_0", "Dense only"),
            make_document("b_0", "Dense and BM25"),
            make_document("c_0", "BM25 only"),
        )
        faiss = FakeFAISS(documents)
        bm25 = FakeBM25(documents)
        reranker = RerankerService(enabled=False)
        service = HybridSearchService(
            faiss_service=faiss,
            bm25_service=bm25,
            reranker_service=reranker,
            cache_service=None,
            dense_k=2,
            bm25_k=2,
            top_k=3,
            rrf_k=60,
            default_strategy="hybrid",
            rerank_enabled=False,
        )
        return service, faiss, bm25

    def test_rrf_merges_by_chunk_id_and_accumulates_scores(self):
        service, faiss, bm25 = self.build_service()

        response = service.search("test query", scope=SEARCH_SCOPE)
        results = response.results
        by_id = {
            result.document.metadata["chunk_id"]: result
            for result in results
        }

        self.assertEqual(faiss.calls, 1)
        self.assertEqual(bm25.calls, 1)
        self.assertEqual(faiss.snapshot_calls, 0)
        self.assertEqual(
            results[0].document.metadata["chunk_id"],
            "b_0",
        )
        self.assertAlmostEqual(
            by_id["b_0"].rrf_score,
            2 / 62,
        )
        self.assertEqual(by_id["b_0"].dense_rank, 2)
        self.assertEqual(by_id["b_0"].bm25_rank, 2)
        self.assertIsNone(by_id["c_0"].dense_score)
        self.assertIsNone(by_id["c_0"].dense_rank)
        self.assertIsNone(by_id["a_0"].bm25_score)
        self.assertIsNone(by_id["a_0"].bm25_rank)

    def test_single_strategies_do_not_call_other_retriever(self):
        service, faiss, bm25 = self.build_service()

        dense_response = service.search(
            "test query",
            strategy="dense",
            scope=SEARCH_SCOPE,
        )
        self.assertEqual(faiss.calls, 1)
        self.assertEqual(bm25.calls, 0)
        self.assertTrue(all(
            result.bm25_rank is None
            for result in dense_response.results
        ))

        bm25_response = service.search(
            "test query",
            strategy="bm25",
            scope=SEARCH_SCOPE,
        )
        self.assertEqual(faiss.calls, 1)
        self.assertEqual(bm25.calls, 1)
        self.assertTrue(all(
            result.dense_rank is None
            for result in bm25_response.results
        ))

    def test_hybrid_results_are_not_reused_from_global_cache(self):
        service, faiss, bm25 = self.build_service()
        cache = CacheService(redis_url=None, ttl=60)
        cache.client = FakeRedis()
        service.cache_service = cache

        first = service.search("test query", scope=SEARCH_SCOPE)
        second = service.search("test query", scope=SEARCH_SCOPE)

        # ACL 结果尚无版本号，不能复用跨用户缓存。
        self.assertFalse(first.cached)
        self.assertFalse(second.cached)
        self.assertEqual(faiss.calls, 2)
        self.assertEqual(bm25.calls, 2)
        self.assertEqual(
            second.results[0].bm25_rank,
            first.results[0].bm25_rank,
        )

    def test_cache_key_changes_with_index_version(self):
        service, faiss, _ = self.build_service()
        cache = CacheService(redis_url=None, ttl=60)
        cache.client = FakeRedis()
        service.cache_service = cache

        first = service.search("test query", scope=SEARCH_SCOPE)
        faiss.version = "v2"
        second = service.search("test query", scope=SEARCH_SCOPE)

        self.assertFalse(first.cached)
        self.assertFalse(second.cached)
        self.assertEqual(faiss.calls, 2)


class FakeCrossEncoder:
    def predict(self, pairs):
        return [0.25, 0.75]


class LockCheckingCrossEncoder:
    def __init__(self):
        self.lock_was_free = False

    def predict(self, pairs):
        self.lock_was_free = not faiss_index_lock._is_owned()
        return [0.9, 0.8, 0.7]


class RerankerServiceTests(unittest.TestCase):
    def test_enabled_without_model_raises_clear_error(self):
        with self.assertRaises(RerankerUnavailableError):
            RerankerService(enabled=True)

    def test_disabled_returns_candidates_without_model(self):
        reranker = RerankerService(enabled=False)
        candidates = [
            HybridSearchResult(
                document=make_document("a_0", "A"),
                rrf_score=0.03,
            ),
            HybridSearchResult(
                document=make_document("b_0", "B"),
                rrf_score=0.02,
            ),
        ]

        results = reranker.rerank(
            "query",
            candidates,
            top_k=2,
            enabled=False,
        )

        self.assertEqual(results, candidates)
        self.assertIsNone(results[0].rerank_score)

    def test_cross_encoder_output_is_not_sigmoided_twice(self):
        reranker = RerankerService(enabled=False)
        reranker.enabled = True
        reranker.mode = "cross_encoder"
        reranker.model = FakeCrossEncoder()
        candidates = [
            HybridSearchResult(
                document=make_document("a_0", "A"),
                rrf_score=0.03,
            ),
            HybridSearchResult(
                document=make_document("b_0", "B"),
                rrf_score=0.02,
            ),
        ]

        results = reranker.rerank(
            "query",
            candidates,
            top_k=2,
        )

        self.assertEqual(results[0].rerank_score, 0.75)
        self.assertEqual(results[1].rerank_score, 0.25)

    def test_cross_encoder_runs_after_faiss_lock_is_released(self):
        service, _, _ = HybridSearchServiceTests().build_service()
        encoder = LockCheckingCrossEncoder()
        service.reranker_service.enabled = True
        service.reranker_service.mode = "cross_encoder"
        service.reranker_service.model_path = "fake-model"
        service.reranker_service.model = encoder

        service.search(
            "test query",
            rerank=True,
            scope=SEARCH_SCOPE,
        )

        self.assertTrue(encoder.lock_was_free)


if __name__ == "__main__":
    unittest.main()
