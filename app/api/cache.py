"""Redis 缓存统计接口。"""

from fastapi import APIRouter, Depends

from app.dependencies import get_cache_service
from app.schemas.cache import CacheStatsResponse
from app.services.cache_service import CacheService


router = APIRouter(
    prefix="/api/v1",
    tags=["Cache"],
)


@router.get(
    "/cache/stats",
    response_model=CacheStatsResponse,
)
def cache_stats(
    cache_service: CacheService = Depends(
        get_cache_service
    ),
):
    """返回 Redis 聚合缓存统计；Redis 不可用时回退到进程统计。"""

    return cache_service.get_stats()
