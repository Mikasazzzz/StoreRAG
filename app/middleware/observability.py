"""HTTP 请求级 Trace 中间件。"""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.services.observability_service import (
    ObservabilityService,
    reset_active_trace,
    set_active_trace,
)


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
