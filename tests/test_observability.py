"""Trace、Token 和 Prometheus 指标测试。"""

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda

from app.api.observability import router as observability_router
from app.middleware.observability import ObservabilityMiddleware
from app.security.dependencies import get_current_principal
from app.security.policies import Principal, Role
from app.services.intent_router_service import IntentDecision
from app.services.rag_graph import build_rag_graph
from app.services.rag_service import RAGService
from app.services.observability_service import (
    ObservabilityService,
    current_trace_id,
    reset_active_trace,
    set_active_trace,
    trace_span,
)


def test_trace_collects_spans_tokens_cost_and_summary():
    service = ObservabilityService(
        input_cost_per_million=2.0,
        output_cost_per_million=4.0,
    )
    active = service.start_trace(
        method="POST",
        path="/api/v1/chat",
        trace_id="trace-test-0001",
    )
    token = set_active_trace(active)
    try:
        with trace_span(
            "retrieval.search",
            {"strategy": "dense", "top_k": 3},
        ):
            pass
        service.record_llm_usage(
            prompt_tokens=1000,
            completion_tokens=500,
            model="test-model",
            estimated=False,
        )
        active.record.conversation_id = "conversation-1"
    finally:
        reset_active_trace(token)
        service.finish_trace(
            active.record,
            status_code=200,
        )

    trace = service.get_trace("trace-test-0001")
    summary = service.summary()

    assert trace["status"] == "ok"
    assert trace["spans"][0]["name"] == "retrieval.search"
    assert trace["total_tokens"] == 1500
    assert trace["estimated_cost_usd"] == 0.004
    assert summary["requests_total"] == 1
    assert summary["total_tokens"] == 1500
    assert summary["recent_traces"][0]["trace_id"] == (
        "trace-test-0001"
    )
    assert 'knowflow_llm_tokens_total{kind="prompt"} 1000' in (
        service.prometheus_text()
    )


def test_middleware_adds_request_id_and_route_template():
    service = ObservabilityService()
    app = FastAPI()
    app.state.observability_service = service
    app.add_middleware(ObservabilityMiddleware)

    @app.get("/items/{item_id}")
    def item(item_id: str):
        with trace_span("item.load"):
            return {
                "item_id": item_id,
                "trace_id": current_trace_id(),
            }

    with TestClient(app) as client:
        response = client.get(
            "/items/42",
            headers={"X-Request-ID": "request-0001"},
        )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "request-0001"
    assert "knowflow;dur=" in response.headers["Server-Timing"]
    assert response.json()["trace_id"] == "request-0001"

    trace = service.get_trace("request-0001")
    assert trace["path"] == "/items/{item_id}"
    assert trace["spans"][0]["name"] == "item.load"


def test_llm_callback_records_provider_usage():
    service = ObservabilityService()
    active = service.start_trace(
        method="POST",
        path="/chat",
    )
    token = set_active_trace(active)
    try:
        handler = service.llm_callback
        handler.on_chat_model_start(
            None,
            [[SimpleNamespace(content="测试问题")]],
            run_id="run-1",
        )
        handler.on_llm_end(
            SimpleNamespace(
                llm_output={
                    "model_name": "qwen3:1.7b",
                    "token_usage": {
                        "prompt_tokens": 12,
                        "completion_tokens": 8,
                    },
                },
                generations=[],
            ),
            run_id="run-1",
        )
    finally:
        reset_active_trace(token)
        service.finish_trace(
            active.record,
            status_code=200,
        )

    trace = service.get_trace(active.record.trace_id)
    assert trace["llm_calls"] == 1
    assert trace["prompt_tokens"] == 12
    assert trace["completion_tokens"] == 8
    assert trace["estimated_token_calls"] == 0


def test_trace_ring_drops_oldest_record_and_index():
    service = ObservabilityService(max_recent_traces=2)

    for index in range(3):
        active = service.start_trace(
            method="GET",
            path=f"/request/{index}",
            trace_id=f"ring-trace-{index:04d}",
        )
        service.finish_trace(
            active.record,
            status_code=200,
        )

    assert service.get_trace("ring-trace-0000") is None
    assert service.get_trace("ring-trace-0001") is not None
    assert service.get_trace("ring-trace-0002") is not None


def test_observability_api_exposes_trace_and_metrics():
    service = ObservabilityService()
    active = service.start_trace(
        method="GET",
        path="/api/v1/search",
        trace_id="trace-api-0001",
        organization_id="org-1",
    )
    service.finish_trace(
        active.record,
        status_code=200,
    )

    app = FastAPI()
    app.state.observability_service = service
    app.include_router(observability_router)
    app.dependency_overrides[get_current_principal] = (
        lambda: Principal(
            user_id="admin-1",
            organization_id="org-1",
            role=Role.ADMIN,
        )
    )

    with TestClient(app) as client:
        summary = client.get(
            "/api/v1/observability/summary"
        )
        trace = client.get(
            "/api/v1/observability/traces/trace-api-0001"
        )
        metrics = client.get("/metrics")

    assert summary.status_code == 200
    assert summary.json()["requests_total"] == 1
    assert trace.status_code == 200
    assert trace.json()["trace_id"] == "trace-api-0001"
    assert metrics.status_code == 200
    assert "knowflow_http_requests_total 1" in metrics.text


def test_observability_api_requires_admin_principal():
    service = ObservabilityService()
    app = FastAPI()
    app.state.observability_service = service
    app.include_router(observability_router)

    with TestClient(app) as client:
        # 未登录：401
        assert client.get(
            "/api/v1/observability/summary"
        ).status_code == 401
        assert client.get("/metrics").status_code == 401

        # 普通登录用户：403，不能读取监控数据
        app.dependency_overrides[get_current_principal] = (
            lambda: Principal(
                user_id="viewer-1",
                organization_id="org-1",
                role=Role.VIEWER,
            )
        )
        assert client.get(
            "/api/v1/observability/summary"
        ).status_code == 403
        assert client.get("/metrics").status_code == 403
        app.dependency_overrides.clear()


class _DirectIntentRouter:
    def route(self, _question):
        return IntentDecision(
            intent="greeting",
            method="rule",
            reason="test",
        )


class _UnusedContextService:
    def __init__(self):
        self.hybrid_search_service = SimpleNamespace(
            default_strategy="dense",
            top_k=3,
            rrf_k=60,
        )


def test_agent_graph_nodes_are_recorded_as_spans():
    service = ObservabilityService()
    active = service.start_trace(
        method="POST",
        path="/api/v1/chat",
    )
    token = set_active_trace(active)
    try:
        rag_service = RAGService(
            context_service=_UnusedContextService(),
            llm=RunnableLambda(lambda _prompt: "unused"),
        )
        graph = build_rag_graph(
            rag_service=rag_service,
            intent_router_service=_DirectIntentRouter(),
        )
        graph.invoke({
            "question": "你好",
            "search_query": "你好",
            "retry_count": 0,
            "generation_retry_count": 0,
        })
    finally:
        reset_active_trace(token)
        service.finish_trace(
            active.record,
            status_code=200,
        )

    trace = service.get_trace(active.record.trace_id)
    names = [
        span["name"]
        for span in trace["spans"]
    ]
    assert "agent.intent_router" in names
    assert "agent.direct_response" in names


def _trace_for(service, trace_id, organization_id):
    active = service.start_trace(
        method="GET",
        path="/api/v1/search",
        trace_id=trace_id,
        organization_id=organization_id,
    )
    service.finish_trace(active.record, status_code=200)
    return active


def test_service_scopes_traces_and_metrics_by_organization():
    """每个组织只能读到自己的 Trace 与聚合指标。"""

    service = ObservabilityService()
    org_a = _trace_for(service, "scope-a-0001", "org-a")
    _trace_for(service, "scope-b-0001", "org-b")
    _trace_for(service, "scope-b-0002", "org-b")
    # 匿名请求（无组织归属）
    _trace_for(service, "scope-anon-001", None)

    # 详情查询：跨组织返回 None
    assert (
        service.get_trace(
            "scope-a-0001", organization_id="org-a"
        )["trace_id"]
        == "scope-a-0001"
    )
    assert (
        service.get_trace(
            "scope-a-0001", organization_id="org-b"
        )
        is None
    )
    assert (
        service.get_trace(
            "scope-anon-001", organization_id="org-a"
        )
        is None
    )

    # 列表查询：只返回本组织
    a_traces = service.recent_traces(
        organization_id="org-a"
    )
    b_traces = service.recent_traces(
        organization_id="org-b"
    )
    assert [t["trace_id"] for t in a_traces] == [
        "scope-a-0001"
    ]
    assert {t["trace_id"] for t in b_traces} == {
        "scope-b-0001",
        "scope-b-0002",
    }

    # 聚合指标：org-b 请求数为 2，org-a 为 1
    assert (
        service.summary(organization_id="org-b")[
            "requests_total"
        ]
        == 2
    )
    assert (
        service.summary(organization_id="org-a")[
            "requests_total"
        ]
        == 1
    )
    # 内部聚合仍为全部 4 条
    assert service.summary()["requests_total"] == 4
    # Prometheus 按组织输出
    assert (
        "knowflow_http_requests_total 2"
        in service.prometheus_text(organization_id="org-b")
    )
    assert (
        "knowflow_http_requests_total 1"
        in service.prometheus_text(organization_id="org-a")
    )


def test_observability_api_isolates_organizations():
    """管理员 A 无法读取组织 B 的 Trace。"""

    service = ObservabilityService()
    _trace_for(service, "api-org-a-0001", "org-a")
    _trace_for(service, "api-org-b-0001", "org-b")

    app = FastAPI()
    app.state.observability_service = service
    app.include_router(observability_router)
    app.dependency_overrides[get_current_principal] = (
        lambda: Principal(
            user_id="admin-a",
            organization_id="org-a",
            role=Role.ADMIN,
        )
    )

    with TestClient(app) as client:
        summary = client.get(
            "/api/v1/observability/summary"
        ).json()
        a_trace = client.get(
            "/api/v1/observability/traces/api-org-a-0001"
        )
        b_trace = client.get(
            "/api/v1/observability/traces/api-org-b-0001"
        )
        listing = client.get(
            "/api/v1/observability/traces"
        ).json()
        metrics = client.get("/metrics").text

    assert summary["requests_total"] == 1
    assert a_trace.status_code == 200
    assert b_trace.status_code == 404
    assert [t["trace_id"] for t in listing] == [
        "api-org-a-0001"
    ]
    assert "knowflow_http_requests_total 1" in metrics


def test_middleware_tags_trace_with_verified_org_from_jwt():
    """中间件从已验签 JWT 提取组织，伪造令牌按匿名处理。"""

    from app.core.config import get_settings
    from app.security.auth import create_access_token

    service = ObservabilityService()
    app = FastAPI()
    app.state.observability_service = service
    app.add_middleware(ObservabilityMiddleware)

    @app.get("/probe")
    def probe():
        return {"ok": True}

    token = create_access_token(
        user_id="user-1",
        organization_id="org-token",
        auth_version=1,
        settings=get_settings(),
    )
    with TestClient(app) as client:
        client.get(
            "/probe",
            headers={"Authorization": f"Bearer {token}"},
        )
        client.get(
            "/probe",
            headers={
                "Authorization": "Bearer forged.invalid.token"
            },
        )

    traces = service.recent_traces()
    tagged = [
        t
        for t in traces
        if t["organization_hash"]
        == ObservabilityService.organization_hash(
            "org-token"
        )
    ]
    assert len(tagged) == 1
    # 伪造令牌对应的 Trace 为匿名归属
    anonymous = [
        t
        for t in traces
        if t["organization_hash"] is None
    ]
    assert len(anonymous) == 1
