"""运行时能力探测与健康状态。"""

import json
import urllib.request

from sqlalchemy import text


class CapabilityService:
    """探测数据库、LLM、索引、缓存和 Reranker 的实际状态。"""

    def __init__(
        self,
        settings,
        session_factory,
        faiss_service,
        cache_service,
        reranker_service,
        observability_service=None,
        tool_gateway_service=None,
    ):
        self.settings = settings
        self.session_factory = session_factory
        self.faiss_service = faiss_service
        self.cache_service = cache_service
        self.reranker_service = reranker_service
        self.observability_service = observability_service
        self.tool_gateway_service = tool_gateway_service

    @staticmethod
    def _component(
        available: bool,
        *,
        required: bool,
        detail: str,
        status: str | None = None,
        degraded: bool | None = None,
    ) -> dict:
        resolved_status = status or (
            "healthy" if available else "unavailable"
        )
        if degraded is None:
            degraded = not available

        return {
            "available": available,
            "required": required,
            "status": resolved_status,
            "degraded": degraded,
            "detail": detail,
        }

    def _database_status(self) -> dict:
        try:
            with self.session_factory() as db:
                db.execute(text("SELECT 1"))
            return self._component(
                True,
                required=True,
                detail="PostgreSQL connection OK",
            )
        except Exception as exc:
            return self._component(
                False,
                required=True,
                detail=type(exc).__name__,
            )

    def _llm_settings(self) -> tuple[str, str, str, str | None]:
        if self.settings.LLM_PROVIDER == "ollama":
            return (
                "ollama",
                self.settings.OLLAMA_MODEL,
                self.settings.OLLAMA_BASE_URL,
                self.settings.OLLAMA_API_KEY or None,
            )

        return (
            "openai_compatible",
            self.settings.LLM_MODEL,
            self.settings.LLM_BASE_URL or "",
            self.settings.LLM_API_KEY or None,
        )

    @staticmethod
    def _models_url(provider: str, base_url: str) -> str:
        """兼容带或不带 `/v1` 的 OpenAI-compatible Base URL。"""

        normalized = base_url.rstrip("/")
        if normalized.endswith("/v1"):
            return f"{normalized}/models"
        if provider == "ollama":
            return f"{normalized}/v1/models"
        return f"{normalized}/models"

    def _llm_status(self) -> dict:
        provider, model, base_url, api_key = self._llm_settings()

        if not model:
            return self._component(
                False,
                required=True,
                detail="LLM model is not configured",
            )

        if not base_url:
            return self._component(
                False,
                required=True,
                detail="LLM base URL is not configured",
            )

        url = self._models_url(provider, base_url)
        headers = {}
        if api_key:
            headers["Authorization"] = (
                f"Bearer {api_key}"
            )

        try:
            request = urllib.request.Request(
                url,
                headers=headers,
            )
            with urllib.request.urlopen(
                request,
                timeout=2,
            ) as response:
                payload = json.loads(
                    response.read().decode("utf-8")
                )
            model_names = {
                item.get("id", "")
                for item in payload.get("data", [])
            }
            if provider == "ollama":
                # Ollama 的 OpenAI-compatible /v1/models 会列出本地模型。
                available = model in model_names
            else:
                # 部分兼容服务不开放模型枚举；接口可达时允许模型列表为空。
                available = not model_names or model in model_names
            detail = (
                f"{model} available"
                if available
                else f"{model} not listed by provider"
            )
            return self._component(
                available,
                required=True,
                detail=detail,
            )
        except Exception as exc:
            return self._component(
                False,
                required=True,
                detail=type(exc).__name__,
            )

    def _faiss_status(self) -> dict:
        try:
            has_index = self.faiss_service.has_index()
            version = (
                self.faiss_service.get_current_index_version()
                if has_index
                else None
            )
            return self._component(
                has_index,
                required=False,
                status="healthy" if has_index else "unavailable",
                degraded=not has_index,
                detail=(
                    f"index version={version}"
                    if has_index
                    else "FAISS index is not available"
                ),
            )
        except Exception as exc:
            return self._component(
                False,
                required=False,
                detail=type(exc).__name__,
            )

    def _redis_status(self) -> dict:
        if self.cache_service.client is None:
            return self._component(
                False,
                required=False,
                detail="Redis is not configured",
            )
        try:
            self.cache_service.client.ping()
            return self._component(
                True,
                required=False,
                detail="Redis connection OK",
            )
        except Exception as exc:
            return self._component(
                False,
                required=False,
                detail=type(exc).__name__,
            )

    def _reranker_status(self) -> dict:
        enabled = bool(
            getattr(self.reranker_service, "enabled", False)
        )
        available = (
            getattr(self.reranker_service, "model", None)
            is not None
        )
        mode = getattr(
            self.reranker_service,
            "mode",
            "disabled",
        )

        if not enabled and not available:
            return self._component(
                False,
                required=False,
                detail="Reranker is disabled by configuration",
                status="disabled",
                degraded=False,
            )

        return self._component(
            available,
            required=False,
            detail=f"mode={mode}",
            status=(
                "healthy" if available else "unavailable"
            ),
            degraded=not available,
        )

    def _observability_status(self) -> dict:
        enabled = bool(
            getattr(self.observability_service, "enabled", False)
        )
        return self._component(
            enabled,
            required=False,
            detail=(
                "Trace and metrics enabled"
                if enabled
                else "Observability is disabled"
            ),
            status="healthy" if enabled else "disabled",
            degraded=False,
        )

    def _tool_gateway_status(self) -> dict:
        enabled = bool(
            getattr(
                self.tool_gateway_service,
                "write_enabled",
                False,
            )
        )
        roles = sorted(
            getattr(
                self.tool_gateway_service,
                "allowed_roles",
                (),
            )
        )
        return self._component(
            enabled,
            required=False,
            detail=(
                f"controlled writes enabled; roles={roles}"
                if enabled
                else "controlled write tools are disabled"
            ),
            status="healthy" if enabled else "disabled",
            degraded=False,
        )

    def inspect(self) -> dict:
        """返回完整后端能力和 readiness 判定。"""

        components = {
            "database": self._database_status(),
            "llm": self._llm_status(),
            "faiss": self._faiss_status(),
            "redis": self._redis_status(),
            "reranker": self._reranker_status(),
        }
        if self.observability_service is not None:
            components["observability"] = (
                self._observability_status()
            )
        if self.tool_gateway_service is not None:
            components["tool_gateway"] = (
                self._tool_gateway_status()
            )
        ready = all(
            item["available"]
            for item in components.values()
            if item["required"]
        )
        degraded = ready and any(
            item.get(
                "degraded",
                not item["available"],
            )
            for item in components.values()
        )

        return {
            "status": (
                "degraded"
                if degraded
                else "ready"
                if ready
                else "not_ready"
            ),
            "ready": ready,
            "components": components,
            "configuration": {
                "deployment_profile": (
                    getattr(
                        self.settings,
                        "DEPLOYMENT_PROFILE",
                        "local",
                    )
                ),
                "llm_provider": self.settings.LLM_PROVIDER,
                "llm_model": (
                    self.settings.OLLAMA_MODEL
                    if self.settings.LLM_PROVIDER == "ollama"
                    else self.settings.LLM_MODEL
                ),
                "retrieval_strategy": (
                    self.settings.RETRIEVAL_STRATEGY
                ),
                "rerank_enabled": self.settings.RERANK_ENABLED,
                "observability_enabled": getattr(
                    self.settings,
                    "OBSERVABILITY_ENABLED",
                    False,
                ),
                "controlled_tools_enabled": getattr(
                    self.settings,
                    "TOOL_WRITE_ENABLED",
                    False,
                ),
                "conversation": {
                    "enabled": getattr(
                        self.settings,
                        "CONVERSATION_ENABLED",
                        False,
                    ),
                    "max_turns": getattr(
                        self.settings,
                        "CONVERSATION_MAX_TURNS",
                        None,
                    ),
                    "max_tokens": getattr(
                        self.settings,
                        "CONVERSATION_MAX_TOKENS",
                        None,
                    ),
                },
            },
        }
