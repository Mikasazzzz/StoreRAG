"""Redis 缓存统计接口的数据模型。"""

from typing import Literal

from pydantic import BaseModel


class CacheCounters(BaseModel):
    """缓存读写事件计数。"""

    lookups: int
    hits: int
    misses: int
    writes: int
    write_attempts: int
    read_errors: int
    write_errors: int
    bypassed: int
    stats_errors: int


class CacheStatsResponse(BaseModel):
    """缓存状态、计数器和命中率。"""

    enabled: bool
    source: Literal["redis", "process"]
    ttl_seconds: int
    stats_key: str
    hit_rate: float
    counters: CacheCounters
