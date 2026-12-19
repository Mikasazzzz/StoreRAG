"""HTTP 请求级 Trace 中间件。"""

from jwt.exceptions import InvalidTokenError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.security.auth import decode_access_token
from app.services.observability_service import (
    ObservabilityService,
    reset_active_trace,
    set_active_trace,
)


def _organization_id_from_request(
    request: Request,
) -> str | None:
    """从已验签的 JWT 提取组织 ID；无效令牌按匿名处理。

    中间件运行在依赖鉴权之前，必须自行验签，绝不能信任未
    验证的声明，否则攻击者可伪造 org_id 污染 Trace 归属。
    """

    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    token = header.split(None, 1)[1]
    try:
        claims = decode_access_token(token)
    except (InvalidTokenError, RuntimeError, ValueError):
        return None
    org_id = claims.get("org_id")
    return org_id if isinstance(org_id, str) else None


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """为请求建立 Trace ID，并在响应后写入指标和响应头。"""

    async def dispatch(self, request: Request, call_next):
        service: ObservabilityService | None = getattr(
            request.app.state,
            "observability_service",
            None,
        )
        if service is None or not service.should_trace(
            request.url.path
        ):
            return await call_next(request)

        active = service.start_trace(
            method=request.method,
            path=request.url.path,
            trace_id=request.headers.get("x-request-id"),
            actor_id=request.headers.get("x-knowflow-user"),
            organization_id=_organization_id_from_request(
                request
            ),
        )
        token = set_active_trace(active)

        try:
            response = await call_next(request)
        except Exception as exc:
            route = request.scope.get("route")
            path_template = getattr(
                route,
                "path",
                "<unmatched>",
            )
            service.finish_trace(
                active.record,
                status_code=500,
                path=path_template,
                error_type=type(exc).__name__,
            )
            reset_active_trace(token)
            raise

        route = request.scope.get("route")
        path_template = getattr(
            route,
            "path",
            "<unmatched>",
        )
        service.finish_trace(
            active.record,
            status_code=response.status_code,
            path=path_template,
        )
        reset_active_trace(token)

        response.headers["X-Request-ID"] = (
            active.record.trace_id
        )
        response.headers["Server-Timing"] = (
            f"knowflow;dur={active.record.duration_ms}"
        )
        return response
