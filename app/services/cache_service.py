"""
封装Redis缓存服务
将检索的结果放到缓存里面，方便下一次同样问题的检索
"""

import json
import logging
import random
from copy import deepcopy
from threading import Lock

from redis import Redis
from redis.exceptions import RedisError


logger = logging.getLogger(__name__)


class CacheService:
    """封装 Redis 读写和缓存运行统计。

    进程内计数器保证 Redis 不可用时仍可观察当前进程情况；Redis Hash
    计数器用于跨线程、跨 Uvicorn worker 汇总缓存命中与写入结果。
    """

    STATS_KEY = "rag:cache:stats:v1"
    COUNTER_FIELDS = (
        "lookups",
        "hits",
        "misses",
        "writes",
        "write_attempts",
        "read_errors",
        "write_errors",
        "bypassed",
        "stats_errors",
    )

    def __init__(
        self,
        redis_url: str | None,
        ttl: int = 300,
    ):
        self.ttl = ttl

        self.client = (
            Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
                retry_on_timeout=False,
                protocol=2,
            )
            if redis_url
            else None
        )
        if self.client is not None:
            print(
        "Redis当前协议:",
        self.client.connection_pool.connection_kwargs.get("protocol")
             )
        self._stats_lock = Lock()
        self._stats = {
            field: 0
            for field in self.COUNTER_FIELDS
        }

    @property
    def enabled(self) -> bool:
        """Redis 客户端已经配置时返回 True。"""

        return self.client is not None

    def _record_local(self, **deltas: int) -> None:
        """原子更新当前进程内的缓存计数器。"""

        with self._stats_lock:
            for field, delta in deltas.items():
                self._stats[field] += delta

    def _persist_stats(self, **deltas: int) -> None:
        """把缓存事件增量写入 Redis，供多进程聚合读取。"""

        if self.client is None:
            return

        try:
            pipeline = self.client.pipeline(
                transaction=False,
            )

            for field, delta in deltas.items():
                if delta:
                    pipeline.hincrby(
                        self.STATS_KEY,
                        field,
                        delta,
                    )

            pipeline.execute()

        except RedisError:
            self._record_local(stats_errors=1)
            logger.warning(
                "写入 Redis 缓存统计失败",
                exc_info=True,
            )

    def _record(
        self,
        *,
        persist: bool,
        **deltas: int,
    ) -> None:
        """同时更新进程内统计和可选的 Redis 聚合统计。"""

        self._record_local(**deltas)

        if persist:
            self._persist_stats(**deltas)

    # 从缓存中根据键值读取数据
    def get(self, key: str):

        if self.client is None:
            self._record(
                persist=False,
                lookups=1,
                bypassed=1,
            )
            return None

        try:
            value = self.client.get(key)

            if value is None:
                self._record(
                    persist=True,
                    lookups=1,
                    misses=1,
                )
                return None

            parsed_value = json.loads(value)
            self._record(
                persist=True,
                lookups=1,
                hits=1,
            )
            return parsed_value

        except RedisError:
            self._record(
                persist=False,
                lookups=1,
                misses=1,
                read_errors=1,
            )
            logger.warning(
                "读取 Redis 缓存失败: %s",
                key,
                exc_info=True,
            )

            return None

        except (TypeError, ValueError):
            self._record(
                persist=True,
                lookups=1,
                misses=1,
                read_errors=1,
            )
            logger.warning(
                "读取 Redis 缓存失败: %s",
                key,
                exc_info=True,
            )

            return None

    # 把数据写入Redis
    def set(self, key: str, value) -> None:

        if self.client is None:
            self._record(
                persist=False,
                write_attempts=1,
                bypassed=1,
            )
            return

        try:
            self.client.set(
                key,
                json.dumps(
                    value,
                    ensure_ascii=False,
                ),
                ex=self.ttl + random.randint(0, 60),
            )

        except RedisError:
            self._record(
                persist=False,
                write_attempts=1,
                write_errors=1,
            )
            logger.warning(
                "写入 Redis 缓存失败: %s",
                key,
                exc_info=True,
            )
            return

        except (TypeError, ValueError):
            self._record(
                persist=True,
                write_attempts=1,
                write_errors=1,
            )
            logger.warning(
                "写入 Redis 缓存失败: %s",
                key,
                exc_info=True,
            )
            return

        self._record(
            persist=True,
            write_attempts=1,
            writes=1,
        )

    def get_stats(self) -> dict:
        """返回缓存状态、聚合计数器和命中率。"""

        with self._stats_lock:
            local_stats = deepcopy(self._stats)

        source = "process"
        counters = local_stats

        if self.client is not None:
            try:
                redis_stats = self.client.hgetall(
                    self.STATS_KEY
                )

            except RedisError:
                self._record_local(stats_errors=1)
                logger.warning(
                    "读取 Redis 缓存统计失败",
                    exc_info=True,
                )

            else:
                if redis_stats:
                    counters = {
                        field: self._to_int(
                            redis_stats.get(field, 0)
                        )
                        for field in self.COUNTER_FIELDS
                    }
                    source = "redis"

        with self._stats_lock:
            counters["stats_errors"] = self._stats[
                "stats_errors"
            ]

        effective_lookups = max(
            counters["lookups"] - counters["bypassed"],
            0,
        )
        hit_rate = (
            counters["hits"] / effective_lookups
            if effective_lookups
            else 0.0
        )

        return {
            "enabled": self.enabled,
            "source": source,
            "ttl_seconds": self.ttl,
            "stats_key": self.STATS_KEY,
            "hit_rate": round(hit_rate, 4),
            "counters": counters,
        }

    @staticmethod
    def _to_int(value) -> int:
        """把 Redis 返回的字符串或字节计数转换成整数。"""

        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    # 关闭 Redis 连接
    def close(self) -> None:

        if self.client is not None:
            self.client.close()
