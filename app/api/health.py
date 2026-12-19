"""liveness、readiness 和能力探测接口。"""

from fastapi import APIRouter, Depends, HTTPException

from app.dependencies import get_capability_service
from app.services.capability_service import CapabilityService


router = APIRouter(tags=["Health"])


@router.get("/health/live")
async def live():
    """只检查进程是否能够响应请求。"""

    return {"status": "alive"}


@router.get("/health/ready")
def ready(
    service: CapabilityService = Depends(
        get_capability_service
    ),
):
    """检查真实依赖；硬依赖不可用时返回 503。"""

    report = service.inspect()
    if not report["ready"]:
        raise HTTPException(
            status_code=503,
            detail=report,
        )
    return report


@router.get("/capabilities")
@router.get(
    "/api/v1/capabilities",
    include_in_schema=False,
)
def capabilities(
    service: CapabilityService = Depends(
        get_capability_service
    ),
):
    """报告当前实际可用后端，不因降级而返回 5xx。"""

    return service.inspect()
