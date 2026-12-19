"""可观测性 API 的响应模型。"""

from typing import Literal

from pydantic import BaseModel, Field


class TraceSpanResponse(BaseModel):
    name: str
    duration_ms: float | None
    status: Literal["ok", "error"]
    error_type: str | None
    attributes: dict


class TraceResponse(BaseModel):
    trace_id: str
    method: str
    path: str
    status_code: int | None
    status: Literal[
        "in_progress",
        "ok",
        "client_error",
        "error",
    ]
    duration_ms: float | None
    error_type: str | None
    actor_hash: str | None
    conversation_id: str | None
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_token_calls: int
    estimated_cost_usd: float
    spans: list[TraceSpanResponse] = Field(
        default_factory=list
    )


class EndpointRequestMetric(BaseModel):
    method: str
    path: str
    status_code: int
    count: int


class ObservabilitySummaryResponse(BaseModel):
    enabled: bool
    source: Literal["process"]
    requests_total: int
    requests_in_progress: int
    request_errors_total: int
    average_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    llm_calls_total: int
    llm_errors_total: int
    prompt_tokens_total: int
    completion_tokens_total: int
    total_tokens: int
    estimated_cost_usd: float
    span_total: int
    span_errors_total: int
    endpoint_requests: list[EndpointRequestMetric]
    recent_traces: list[TraceResponse]
