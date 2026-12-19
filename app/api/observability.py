"""Trace 查询、运行指标和 Prometheus 输出。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse

from app.dependencies import get_observability_service
from app.schemas.observability import (
    ObservabilitySummaryResponse,
    TraceResponse,
)
from app.security.dependencies import get_admin_principal
from app.security.policies import Principal
from app.services.observability_service import ObservabilityService


# 监控接口（含 /metrics）统一要求管理员 JWT。
# 前端管理员入口只控制界面，不能替代 API 授权。
router = APIRouter(
    tags=["Observability"],
    dependencies=[Depends(get_admin_principal)],
)


@router.get(
    "/api/v1/observability/summary",
    response_model=ObservabilitySummaryResponse,
)
def observability_summary(
    limit: int = Query(default=20, ge=1, le=200),
    service: ObservabilityService = Depends(
        get_observability_service
    ),
    principal: Principal = Depends(get_admin_principal),
):
    """返回本组织的延迟、Token、错误和最近 Trace 汇总。"""

    return service.summary(
        limit=limit,
        organization_id=principal.organization_id,
    )


@router.get(
    "/api/v1/observability/traces",
    response_model=list[TraceResponse],
)
def recent_traces(
    limit: int = Query(default=20, ge=1, le=200),
    service: ObservabilityService = Depends(
        get_observability_service
    ),
    principal: Principal = Depends(get_admin_principal),
):
    """返回本组织最近请求的摘要，不包含问题或回答正文。"""

    return service.recent_traces(
        limit=limit,
        organization_id=principal.organization_id,
    )


@router.get(
    "/api/v1/observability/traces/{trace_id}",
    response_model=TraceResponse,
)
def trace_detail(
    trace_id: str,
    service: ObservabilityService = Depends(
        get_observability_service
    ),
    principal: Principal = Depends(get_admin_principal),
):
    """查询本组织某个请求的节点级耗时。"""

    trace = service.get_trace(
        trace_id,
        organization_id=principal.organization_id,
    )
    if trace is None:
        raise HTTPException(
            status_code=404,
            detail="Trace 不存在、无权访问或已超出进程保留窗口",
        )
    return trace


@router.get(
    "/metrics",
    response_class=PlainTextResponse,
    include_in_schema=False,
)
def prometheus_metrics(
    service: ObservabilityService = Depends(
        get_observability_service
    ),
    principal: Principal = Depends(get_admin_principal),
):
    """输出本组织 Prometheus text exposition 格式指标。"""

    return PlainTextResponse(
        service.prometheus_text(
            organization_id=principal.organization_id
        ),
        media_type="text/plain; version=0.0.4",
    )
