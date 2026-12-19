"""核心观测服务：Trace 管理、耗时统计、Token、成本、指标汇总

Trace 只保存结构化诊断信息，不保存问题正文、回答正文、API Key 或确认令牌。
当前实现面向单进程部署，最近 Trace 和聚合指标保存在进程内。
"""

from __future__ import annotations

from collections import Counter, deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from hashlib import sha256
from math import ceil
from threading import Lock
from time import perf_counter
from typing import Callable
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler


TRACE_ID_PATTERN = r"^[A-Za-z0-9._-]{8,128}$"

# 查询方法用哨兵区分「未指定组织（返回全部，仅内部/测试使用）」
# 与「组织哈希为 None（未关联组织的请求）」。
_UNSET = object()


@dataclass
class TraceSpan:
    """一个节点或外部调用的耗时片段。"""

    name: str
    started_at: float
    attributes: dict = field(default_factory=dict)
    duration_ms: float | None = None
    status: str = "ok"
    error_type: str | None = None

    def finish(
        self,
        *,
        status: str = "ok",
        error_type: str | None = None,
    ) -> None:
        self.duration_ms = round(
            (perf_counter() - self.started_at) * 1000,
            2,
        )
        self.status = status
        self.error_type = error_type

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "error_type": self.error_type,
            "attributes": dict(self.attributes),
        }


@dataclass
class TraceRecord:
    """一次 HTTP 请求的完整轻量 Trace。"""

    trace_id: str
    method: str
    path: str
    started_at: float
    actor_hash: str | None = None
    organization_hash: str | None = None
    conversation_id: str | None = None
    status_code: int | None = None
    status: str = "in_progress"
    duration_ms: float | None = None
    error_type: str | None = None
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_token_calls: int = 0
    estimated_cost_usd: float = 0.0
    spans: list[TraceSpan] = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def as_dict(self, *, include_spans: bool = True) -> dict:
        result = {
            "trace_id": self.trace_id,
            "method": self.method,
            "path": self.path,
            "status_code": self.status_code,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "error_type": self.error_type,
            "actor_hash": self.actor_hash,
            "organization_hash": self.organization_hash,
            "conversation_id": self.conversation_id,
            "llm_calls": self.llm_calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "estimated_token_calls": self.estimated_token_calls,
            "estimated_cost_usd": round(
                self.estimated_cost_usd,
                8,
            ),
        }
        if include_spans:
            result["spans"] = [
                span.as_dict()
                for span in self.spans
            ]
        return result


@dataclass
class _OrgMetrics:
    """单个组织（或匿名请求）的聚合指标。"""

    in_progress: int = 0
    requests_total: int = 0
    request_errors: int = 0
    duration_total_ms: float = 0.0
    llm_calls: int = 0
    llm_errors: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost: float = 0.0
    span_total: int = 0
    span_errors: int = 0
    endpoint_requests: Counter = field(
        default_factory=Counter
    )


@dataclass(frozen=True)
class ActiveTrace:
    """ContextVar 中保存的当前请求 Trace 与服务引用。"""

    record: TraceRecord
    service: "ObservabilityService"


_active_trace: ContextVar[ActiveTrace | None] = ContextVar(
    "knowflow_active_trace",
    default=None,
)


def current_trace() -> TraceRecord | None:
    """返回当前线程/异步上下文中的 Trace。"""

    active = _active_trace.get()
    return active.record if active is not None else None


def current_trace_id() -> str | None:
    """返回可供 API 响应关联的 Trace ID。"""

    trace = current_trace()
    return trace.trace_id if trace is not None else None


def set_active_trace(active: ActiveTrace | None):
    """设置当前 Trace，并返回用于恢复上下文的 Token。"""

    return _active_trace.set(active)


def reset_active_trace(token) -> None:
    """恢复调用前的 Trace 上下文。"""

    _active_trace.reset(token)


def _safe_attributes(attributes: dict | None) -> dict:
    """只保留低基数、短小的诊断字段。"""

    result = {}
    for key, value in (attributes or {}).items():
        if not isinstance(key, str) or len(key) > 64:
            continue
        if isinstance(value, (bool, int, float)) or value is None:
            result[key] = value
        elif isinstance(value, str):
            result[key] = value[:200]
    return result


@contextmanager
def trace_span(
    name: str,
    attributes: dict | None = None,
):
    """记录一个同步执行片段；没有活动 Trace 时完全透明。"""

    active = _active_trace.get()
    if active is None:
        yield None
        return

    span = TraceSpan(
        name=name,
        started_at=perf_counter(),
        attributes=_safe_attributes(attributes),
    )
    try:
        yield span
    except Exception as exc:
        span.finish(
            status="error",
            error_type=type(exc).__name__,
        )
        active.service.add_span(active.record, span)
        raise
    else:
        span.finish()
        active.service.add_span(active.record, span)


def traced_node(name: str, function: Callable) -> Callable:
    """包装 LangGraph 节点，使每次节点执行都有耗时和异常状态。"""

    @wraps(function)
    def wrapped(*args, **kwargs):
        with trace_span(name):
            return function(*args, **kwargs)

    return wrapped


def _estimate_tokens(text: str) -> int:
    """无真实 usage 时的保守中英混合估算。"""

    cjk_count = sum(
        1
        for character in text
        if "\u4e00" <= character <= "\u9fff"
    )
    other_count = max(0, len(text) - cjk_count)
    return cjk_count + ceil(other_count / 4)


class LLMTraceCallbackHandler(BaseCallbackHandler):
    """从 LangChain 回调中采集模型、Token 和调用结果。"""

    def __init__(self, service: "ObservabilityService"):
        self.service = service
        self._pending_prompts: dict[str, str] = {}
        self._lock = Lock()

    def _store_prompt(self, run_id, prompt: str) -> None:
        with self._lock:
            self._pending_prompts[str(run_id)] = prompt[:100_000]

    def on_chat_model_start(
        self,
        serialized,
        messages,
        *,
        run_id,
        **kwargs,
    ) -> None:
        prompt = "\n".join(
            str(message.content)
            for batch in messages
            for message in batch
        )
        self._store_prompt(run_id, prompt)

    def on_llm_start(
        self,
        serialized,
        prompts,
        *,
        run_id,
        **kwargs,
    ) -> None:
        self._store_prompt(run_id, "\n".join(prompts))

    def on_llm_end(
        self,
        response,
        *,
        run_id,
        **kwargs,
    ) -> None:
        key = str(run_id)
        with self._lock:
            prompt = self._pending_prompts.pop(key, "")

        llm_output = response.llm_output or {}
        generation = (
            response.generations[0][0]
            if response.generations
            and response.generations[0]
            else None
        )
        generated_text = (
            getattr(generation, "text", "") or ""
        )

        usage = (
            llm_output.get("token_usage")
            or llm_output.get("usage")
            or {}
        )
        if not usage and generation is not None:
            message = getattr(generation, "message", None)
            response_metadata = (
                getattr(message, "response_metadata", None)
                or {}
            )
            usage = (
                getattr(message, "usage_metadata", None)
                or response_metadata.get(
                    "token_usage",
                    {},
                )
                or {}
            )

        prompt_tokens = (
            usage.get("prompt_tokens")
            or usage.get("input_tokens")
        )
        completion_tokens = (
            usage.get("completion_tokens")
            or usage.get("output_tokens")
        )
        estimated = (
            prompt_tokens is None
            or completion_tokens is None
        )
        if prompt_tokens is None:
            prompt_tokens = _estimate_tokens(prompt)
        if completion_tokens is None:
            completion_tokens = _estimate_tokens(
                generated_text
            )

        model = (
            llm_output.get("model_name")
            or llm_output.get("model")
            or "configured-model"
        )
        self.service.record_llm_usage(
            prompt_tokens=int(prompt_tokens),
            completion_tokens=int(completion_tokens),
            model=str(model),
            estimated=estimated,
        )

    def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id,
        **kwargs,
    ) -> None:
        with self._lock:
            self._pending_prompts.pop(str(run_id), None)
        self.service.record_llm_error(type(error).__name__)


class ObservabilityService:
    """维护进程内 Trace 环形缓冲和低基数聚合指标。"""

    def __init__(
        self,
        *,
        enabled: bool = True,
        max_recent_traces: int = 200,
        max_spans_per_trace: int = 100,
        input_cost_per_million: float = 0.0,
        output_cost_per_million: float = 0.0,
        excluded_path_prefixes: tuple[str, ...] = (
            "/health",
            "/metrics",
            "/docs",
            "/redoc",
            "/openapi.json",
        ),
    ):
        if max_recent_traces < 1:
            raise ValueError(
                "OBSERVABILITY_MAX_RECENT_TRACES 必须大于 0"
            )
        if max_spans_per_trace < 1:
            raise ValueError(
                "OBSERVABILITY_MAX_SPANS_PER_TRACE 必须大于 0"
            )

        self.enabled = enabled
        self.max_spans_per_trace = max_spans_per_trace
        self.input_cost_per_million = max(
            input_cost_per_million,
            0.0,
        )
        self.output_cost_per_million = max(
            output_cost_per_million,
            0.0,
        )
        self.excluded_path_prefixes = excluded_path_prefixes
        self._recent = deque(maxlen=max_recent_traces)
        self._by_id: dict[str, TraceRecord] = {}
        self._lock = Lock()
        # 聚合指标按组织哈希分桶；None 表示无组织归属的请求。
        self._stats: dict[str | None, _OrgMetrics] = {}
        self.llm_callback = LLMTraceCallbackHandler(self)

    def _stats_for(
        self,
        organization_hash: str | None,
    ) -> _OrgMetrics:
        """返回指定组织的累加桶（调用方需持有 self._lock）。"""

        stats = self._stats.get(organization_hash)
        if stats is None:
            stats = _OrgMetrics()
            self._stats[organization_hash] = stats
        return stats

    def should_trace(self, path: str) -> bool:
        return (
            self.enabled
            and not any(
                path.startswith(prefix)
                for prefix in self.excluded_path_prefixes
            )
        )

    @staticmethod
    def normalize_trace_id(
        candidate: str | None,
    ) -> str:
        import re

        if candidate and re.fullmatch(
            TRACE_ID_PATTERN,
            candidate,
        ):
            return candidate
        return uuid4().hex

    @staticmethod
    def _actor_hash(actor_id: str | None) -> str | None:
        if not actor_id:
            return None
        return sha256(
            actor_id.encode("utf-8")
        ).hexdigest()[:16]

    @staticmethod
    def organization_hash(
        organization_id: str | None,
    ) -> str | None:
        """把组织 ID 转成不可逆的短哈希，用于 Trace 归属标记。"""

        if not organization_id:
            return None
        return sha256(
            organization_id.encode("utf-8")
        ).hexdigest()[:16]

    def start_trace(
        self,
        *,
        method: str,
        path: str,
        trace_id: str | None = None,
        actor_id: str | None = None,
        organization_id: str | None = None,
    ) -> ActiveTrace:
        record = TraceRecord(
            trace_id=self.normalize_trace_id(trace_id),
            method=method,
            path=path,
            started_at=perf_counter(),
            actor_hash=self._actor_hash(actor_id),
            organization_hash=self.organization_hash(
                organization_id
            ),
        )
        with self._lock:
            self._stats_for(
                record.organization_hash
            ).in_progress += 1
        return ActiveTrace(record=record, service=self)

    def finish_trace(
        self,
        record: TraceRecord,
        *,
        status_code: int,
        path: str | None = None,
        error_type: str | None = None,
    ) -> None:
        record.path = path or record.path
        record.status_code = status_code
        record.duration_ms = round(
            (perf_counter() - record.started_at) * 1000,
            2,
        )
        record.error_type = error_type
        record.status = (
            "ok"
            if status_code < 400
            else "error"
            if status_code >= 500 or error_type
            else "client_error"
        )

        with self._lock:
            stats = self._stats_for(
                record.organization_hash
            )
            stats.in_progress = max(
                0,
                stats.in_progress - 1,
            )
            stats.requests_total += 1
            stats.duration_total_ms += record.duration_ms
            if record.status == "error":
                stats.request_errors += 1
            stats.endpoint_requests[
                (
                    record.method,
                    record.path,
                    status_code,
                )
            ] += 1

            if len(self._recent) >= self._recent.maxlen:
                expired = self._recent[-1]
                self._by_id.pop(expired.trace_id, None)
            self._by_id[record.trace_id] = record
            self._recent.appendleft(record)

    def add_span(
        self,
        record: TraceRecord,
        span: TraceSpan,
    ) -> None:
        with self._lock:
            if len(record.spans) < self.max_spans_per_trace:
                record.spans.append(span)
            stats = self._stats_for(
                record.organization_hash
            )
            stats.span_total += 1
            if span.status == "error":
                stats.span_errors += 1

    def annotate(
        self,
        *,
        conversation_id: str | None = None,
    ) -> None:
        trace = current_trace()
        if trace is not None and conversation_id:
            trace.conversation_id = conversation_id[:64]

    def record_llm_usage(
        self,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        model: str,
        estimated: bool,
    ) -> None:
        prompt_tokens = max(0, prompt_tokens)
        completion_tokens = max(0, completion_tokens)
        cost = (
            prompt_tokens
            / 1_000_000
            * self.input_cost_per_million
            + completion_tokens
            / 1_000_000
            * self.output_cost_per_million
        )

        with self._lock:
            trace = current_trace()
            stats = self._stats_for(
                trace.organization_hash
                if trace is not None
                else None
            )
            stats.llm_calls += 1
            stats.prompt_tokens += prompt_tokens
            stats.completion_tokens += completion_tokens
            stats.estimated_cost += cost
            if trace is not None:
                trace.llm_calls += 1
                trace.prompt_tokens += prompt_tokens
                trace.completion_tokens += completion_tokens
                trace.estimated_cost_usd += cost
                if estimated:
                    trace.estimated_token_calls += 1

    def record_llm_error(self, error_type: str) -> None:
        with self._lock:
            trace = current_trace()
            self._stats_for(
                trace.organization_hash
                if trace is not None
                else None
            ).llm_errors += 1
        trace = current_trace()
        if trace is not None:
            span = TraceSpan(
                name="llm.error",
                started_at=perf_counter(),
                attributes={"model_error": error_type},
            )
            span.finish(
                status="error",
                error_type=error_type,
            )
            self.add_span(trace, span)

    def _merged_stats(self) -> _OrgMetrics:
        """合并所有组织桶（调用方需持有 self._lock）。"""

        merged = _OrgMetrics()
        for stats in self._stats.values():
            merged.in_progress += stats.in_progress
            merged.requests_total += stats.requests_total
            merged.request_errors += stats.request_errors
            merged.duration_total_ms += (
                stats.duration_total_ms
            )
            merged.llm_calls += stats.llm_calls
            merged.llm_errors += stats.llm_errors
            merged.prompt_tokens += stats.prompt_tokens
            merged.completion_tokens += (
                stats.completion_tokens
            )
            merged.estimated_cost += stats.estimated_cost
            merged.span_total += stats.span_total
            merged.span_errors += stats.span_errors
            merged.endpoint_requests.update(
                stats.endpoint_requests
            )
        return merged

    def _matches_org(
        self,
        record: TraceRecord,
        organization_id: str | object,
    ) -> bool:
        """判断 Trace 是否属于指定组织。

        _UNSET 表示内部/测试调用，不做过滤。API 层总是传入
        明确的组织 ID，因此匿名归属（None）不会被管理员读到。
        """

        if organization_id is _UNSET:
            return True
        return record.organization_hash == (
            self.organization_hash(organization_id)
        )

    def get_trace(
        self,
        trace_id: str,
        organization_id: str | object = _UNSET,
    ) -> dict | None:
        with self._lock:
            record = self._by_id.get(trace_id)
            if record is None or not self._matches_org(
                record,
                organization_id,
            ):
                return None
            return record.as_dict()

    def recent_traces(
        self,
        limit: int = 20,
        organization_id: str | object = _UNSET,
    ) -> list[dict]:
        with self._lock:
            records = [
                record
                for record in self._recent
                if self._matches_org(record, organization_id)
            ][:limit]
        return [
            record.as_dict(include_spans=False)
            for record in records
        ]

    @staticmethod
    def _percentile(
        values: list[float],
        percentile: float,
    ) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        index = min(
            len(ordered) - 1,
            max(0, ceil(len(ordered) * percentile) - 1),
        )
        return round(ordered[index], 2)

    def summary(
        self,
        limit: int = 20,
        organization_id: str | object = _UNSET,
    ) -> dict:
        with self._lock:
            if organization_id is _UNSET:
                stats = self._merged_stats()
                recent = list(self._recent)
            else:
                org_hash = self.organization_hash(
                    organization_id
                )
                stats = self._stats.get(
                    org_hash,
                    _OrgMetrics(),
                )
                recent = [
                    record
                    for record in self._recent
                    if record.organization_hash == org_hash
                ]
            durations = [
                record.duration_ms
                for record in recent[:max(limit, 1)]
                if record.duration_ms is not None
            ]
            endpoint_requests = [
                {
                    "method": method,
                    "path": path,
                    "status_code": status,
                    "count": count,
                }
                for (
                    method,
                    path,
                    status,
                ), count in sorted(
                    stats.endpoint_requests.items()
                )
            ]
            data = {
                "enabled": self.enabled,
                "source": "process",
                "requests_total": stats.requests_total,
                "requests_in_progress": stats.in_progress,
                "request_errors_total": (
                    stats.request_errors
                ),
                "average_latency_ms": round(
                    stats.duration_total_ms
                    / stats.requests_total,
                    2,
                )
                if stats.requests_total
                else 0.0,
                "p50_latency_ms": self._percentile(
                    durations,
                    0.50,
                ),
                "p95_latency_ms": self._percentile(
                    durations,
                    0.95,
                ),
                "llm_calls_total": stats.llm_calls,
                "llm_errors_total": stats.llm_errors,
                "prompt_tokens_total": (
                    stats.prompt_tokens
                ),
                "completion_tokens_total": (
                    stats.completion_tokens
                ),
                "total_tokens": (
                    stats.prompt_tokens
                    + stats.completion_tokens
                ),
                "estimated_cost_usd": round(
                    stats.estimated_cost,
                    8,
                ),
                "span_total": stats.span_total,
                "span_errors_total": stats.span_errors,
                "endpoint_requests": endpoint_requests,
            }
            data["recent_traces"] = [
                record.as_dict(include_spans=False)
                for record in recent[:limit]
            ]
        return data

    def prometheus_text(
        self,
        organization_id: str | object = _UNSET,
    ) -> str:
        snapshot = self.summary(
            limit=1,
            organization_id=organization_id,
        )
        lines = [
            "# HELP knowflow_http_requests_total Total HTTP requests.",
            "# TYPE knowflow_http_requests_total counter",
            (
                "knowflow_http_requests_total "
                f"{snapshot['requests_total']}"
            ),
            "# HELP knowflow_http_request_errors_total "
            "Total 5xx or exceptional HTTP requests.",
            "# TYPE knowflow_http_request_errors_total counter",
            (
                "knowflow_http_request_errors_total "
                f"{snapshot['request_errors_total']}"
            ),
            "# HELP knowflow_http_requests_in_progress "
            "Current in-flight requests.",
            "# TYPE knowflow_http_requests_in_progress gauge",
            (
                "knowflow_http_requests_in_progress "
                f"{snapshot['requests_in_progress']}"
            ),
            "# HELP knowflow_llm_calls_total Total LLM calls.",
            "# TYPE knowflow_llm_calls_total counter",
            (
                "knowflow_llm_calls_total "
                f"{snapshot['llm_calls_total']}"
            ),
            "# HELP knowflow_llm_tokens_total Total LLM tokens.",
            "# TYPE knowflow_llm_tokens_total counter",
            (
                'knowflow_llm_tokens_total{kind="prompt"} '
                f"{snapshot['prompt_tokens_total']}"
            ),
            (
                'knowflow_llm_tokens_total{kind="completion"} '
                f"{snapshot['completion_tokens_total']}"
            ),
            "# HELP knowflow_estimated_cost_usd "
            "Configured-price LLM cost estimate.",
            "# TYPE knowflow_estimated_cost_usd counter",
            (
                "knowflow_estimated_cost_usd "
                f"{snapshot['estimated_cost_usd']}"
            ),
            "# HELP knowflow_request_latency_ms "
            "Recent request latency percentiles.",
            "# TYPE knowflow_request_latency_ms gauge",
            (
                'knowflow_request_latency_ms{quantile="0.50"} '
                f"{snapshot['p50_latency_ms']}"
            ),
            (
                'knowflow_request_latency_ms{quantile="0.95"} '
                f"{snapshot['p95_latency_ms']}"
            ),
        ]
        return "\n".join(lines) + "\n"
