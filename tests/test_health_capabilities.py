"""健康检查与能力探测测试。"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.health import router as health_router
from app.services.capability_service import CapabilityService


class FakeCapabilityService:
    def __init__(self, report):
        self.report = report

    def inspect(self):
        return self.report


def test_live_and_capabilities_endpoints():
    report = {
        "status": "degraded",
        "ready": True,
        "components": {
            "redis": {
                "available": False,
                "required": False,
                "detail": "not configured",
            },
        },
        "configuration": {},
    }
    app = FastAPI()
    app.state.capability_service = FakeCapabilityService(
        report
    )
    app.include_router(health_router)

    with TestClient(app) as client:
        live = client.get("/health/live")
        capabilities = client.get("/api/v1/capabilities")
        canonical_capabilities = client.get("/capabilities")
        ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "alive"}
    assert capabilities.status_code == 200
    assert capabilities.json()["status"] == "degraded"
    assert canonical_capabilities.status_code == 200
    assert canonical_capabilities.json() == capabilities.json()
    assert ready.status_code == 200


def test_readiness_returns_503_for_hard_dependency_failure():
    report = {
        "status": "not_ready",
        "ready": False,
        "components": {},
        "configuration": {},
    }
    app = FastAPI()
    app.state.capability_service = FakeCapabilityService(
        report
    )
    app.include_router(health_router)

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["detail"]["ready"] is False


def test_capability_service_marks_optional_failures_degraded(
    monkeypatch,
):
    db = MagicMock()
    session_factory = MagicMock()
    session_factory.return_value.__enter__.return_value = db

    faiss = MagicMock()
    faiss.has_index.return_value = True
    faiss.get_current_index_version.return_value = "v1"

    cache = MagicMock()
    cache.client = MagicMock()
    cache.client.ping.side_effect = RuntimeError("redis down")

    reranker = MagicMock()
    reranker.model = None
    reranker.mode = "disabled"

    settings = SimpleNamespace(
        LLM_PROVIDER="ollama",
        OLLAMA_MODEL="qwen3:1.7b",
        OLLAMA_BASE_URL="http://localhost:11434/v1",
        OLLAMA_API_KEY="ollama",
        LLM_MODEL="unused",
        LLM_BASE_URL=None,
        RETRIEVAL_STRATEGY="dense",
        RERANK_ENABLED=False,
    )
    service = CapabilityService(
        settings=settings,
        session_factory=session_factory,
        faiss_service=faiss,
        cache_service=cache,
        reranker_service=reranker,
    )
    monkeypatch.setattr(
        service,
        "_llm_status",
        lambda: {
            "available": True,
            "required": True,
            "detail": "ollama ok",
        },
    )

    report = service.inspect()

    assert report["ready"] is True
    assert report["status"] == "degraded"
    assert report["components"]["redis"]["available"] is False
    assert report["components"]["reranker"]["available"] is False


def test_disabled_reranker_is_not_reported_as_degraded(
    monkeypatch,
):
    session_factory = MagicMock()
    session_factory.return_value.__enter__.return_value = (
        MagicMock()
    )

    faiss = MagicMock()
    faiss.has_index.return_value = True
    faiss.get_current_index_version.return_value = "v1"

    cache = MagicMock()
    cache.client = MagicMock()

    reranker = SimpleNamespace(
        enabled=False,
        model=None,
        mode="disabled",
    )
    settings = SimpleNamespace(
        LLM_PROVIDER="ollama",
        OLLAMA_MODEL="qwen3:1.7b",
        OLLAMA_BASE_URL="http://localhost:11434/v1",
        OLLAMA_API_KEY="ollama",
        LLM_MODEL="unused",
        LLM_BASE_URL=None,
        RETRIEVAL_STRATEGY="dense",
        RERANK_ENABLED=False,
    )
    service = CapabilityService(
        settings=settings,
        session_factory=session_factory,
        faiss_service=faiss,
        cache_service=cache,
        reranker_service=reranker,
    )
    monkeypatch.setattr(
        service,
        "_llm_status",
        lambda: service._component(
            True,
            required=True,
            detail="ollama ok",
        ),
    )

    report = service.inspect()

    assert report["ready"] is True
    assert report["status"] == "ready"
    assert report["components"]["reranker"]["status"] == (
        "disabled"
    )
    assert report["components"]["reranker"]["degraded"] is False


def test_ollama_capability_uses_models_endpoint_and_auth(
    monkeypatch,
):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "data": [{"id": "qwen3:1.7b"}],
            }).encode("utf-8")

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["authorization"] = (
            request.get_header("Authorization")
        )
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(
        "app.services.capability_service.urllib.request.urlopen",
        fake_urlopen,
    )

    settings = SimpleNamespace(
        LLM_PROVIDER="ollama",
        OLLAMA_MODEL="qwen3:1.7b",
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_API_KEY="ollama",
        LLM_MODEL="unused",
        LLM_BASE_URL=None,
    )
    service = CapabilityService(
        settings=settings,
        session_factory=None,
        faiss_service=None,
        cache_service=None,
        reranker_service=None,
    )

    status = service._llm_status()

    assert status["available"] is True
    assert captured["url"] == (
        "http://localhost:11434/v1/models"
    )
    assert captured["authorization"] == "Bearer ollama"
    assert captured["timeout"] == 2
