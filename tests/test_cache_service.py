"""Redis 缓存统计和 FAISS 检索缓存序列化测试。"""

import tempfile
import unittest
from pathlib import Path

from redis.exceptions import RedisError

from app.services.cache_service import CacheService
from app.services.faiss_service import FAISSService
from tests.fakes import FakeEmbeddingService
from tests.test_ingestion_and_index import make_chunks


class FakePipeline:
    def __init__(self, stats):
        self.stats = stats
        self.operations = []

    def hincrby(self, key, field, delta):
        self.operations.append((key, field, delta))

    def execute(self):
        for _, field, delta in self.operations:
            self.stats[field] = (
                int(self.stats.get(field, 0)) + delta
            )


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.stats = {}
        self.closed = False

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value
        return True

    def pipeline(self, transaction=False):
        return FakePipeline(self.stats)

    def hgetall(self, key):
        return dict(self.stats)

    def close(self):
        self.closed = True


class FailingRedis(FakeRedis):
    def get(self, key):
        raise RedisError("redis unavailable")

    def pipeline(self, transaction=False):
        raise RedisError("redis unavailable")

    def hgetall(self, key):
        raise RedisError("redis unavailable")


class CacheServiceStatsTests(unittest.TestCase):
    def test_records_hit_miss_write_and_hit_rate(self):
        service = CacheService(
            redis_url=None,
            ttl=60,
        )
        service.client = FakeRedis()

        self.assertIsNone(service.get("missing"))
        service.set("cached", {"answer": 42})
        self.assertEqual(
            service.get("cached"),
            {"answer": 42},
        )

        stats = service.get_stats()

        self.assertTrue(stats["enabled"])
        self.assertEqual(stats["source"], "redis")
        self.assertEqual(stats["counters"]["lookups"], 2)
        self.assertEqual(stats["counters"]["hits"], 1)
        self.assertEqual(stats["counters"]["misses"], 1)
        self.assertEqual(stats["counters"]["writes"], 1)
        self.assertEqual(stats["counters"]["write_attempts"], 1)
        self.assertEqual(stats["hit_rate"], 0.5)

    def test_falls_back_to_process_stats_on_redis_read_error(self):
        service = CacheService(
            redis_url=None,
            ttl=60,
        )
        service.client = FailingRedis()

        with self.assertLogs(
            "app.services.cache_service",
            level="WARNING",
        ):
            self.assertIsNone(service.get("broken"))
            stats = service.get_stats()

        self.assertEqual(stats["source"], "process")
        self.assertEqual(stats["counters"]["read_errors"], 1)
        self.assertEqual(stats["counters"]["misses"], 1)
        self.assertEqual(stats["counters"]["stats_errors"], 1)

    def test_disabled_cache_reports_bypassed_operations(self):
        service = CacheService(
            redis_url=None,
            ttl=60,
        )

        self.assertIsNone(service.get("key"))
        service.set("key", "value")
        stats = service.get_stats()

        self.assertFalse(stats["enabled"])
        self.assertEqual(stats["source"], "process")
        self.assertEqual(stats["counters"]["bypassed"], 2)


class FAISSSearchCacheTests(unittest.TestCase):
    def test_search_results_round_trip_through_redis_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = CacheService(
                redis_url=None,
                ttl=60,
            )
            service.client = FakeRedis()
            faiss_service = FAISSService(
                index_dir=Path(temp_dir),
                embedding_service=FakeEmbeddingService(),
                cache_service=service,
            )
            faiss_service.build_index(
                make_chunks("cache", 1)
            )
            faiss_service.save_index()

            first_results = faiss_service.search(
                "cache 知识片段",
                k=1,
            )
            second_results = faiss_service.search(
                "cache 知识片段",
                k=1,
            )

            self.assertIsInstance(
                first_results[0][0].page_content,
                str,
            )
            self.assertEqual(
                second_results[0][0].page_content,
                first_results[0][0].page_content,
            )
            self.assertEqual(
                second_results[0][0].metadata,
                first_results[0][0].metadata,
            )

            stats = service.get_stats()
            self.assertEqual(stats["counters"]["lookups"], 2)
            self.assertEqual(stats["counters"]["hits"], 1)
            self.assertEqual(stats["counters"]["misses"], 1)
            self.assertEqual(stats["counters"]["writes"], 1)


if __name__ == "__main__":
    unittest.main()
