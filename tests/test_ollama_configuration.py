"""Ollama LLM 配置测试。"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.rag_service import RAGService


def test_default_llm_is_local_ollama(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)

    settings = Settings(_env_file=None)

    assert settings.LLM_PROVIDER == "ollama"
    assert settings.OLLAMA_MODEL == "qwen3:1.7b"
    assert settings.OLLAMA_BASE_URL == (
        "http://127.0.0.1:11434/v1"
    )


def test_ollama_llm_arguments():
    settings = SimpleNamespace(
        LLM_PROVIDER="ollama",
        OLLAMA_MODEL="qwen3:1.7b",
        OLLAMA_BASE_URL="http://127.0.0.1:11434/v1",
        OLLAMA_API_KEY="ollama",
        OLLAMA_TIMEOUT_SECONDS=120,
    )

    with patch(
        "app.services.rag_service.ChatOpenAI"
    ) as llm_class:
        result = RAGService._create_llm(settings)

    assert result is llm_class.return_value
    llm_class.assert_called_once_with(
        model="qwen3:1.7b",
        api_key="ollama",
        base_url="http://127.0.0.1:11434/v1",
        temperature=0,
        timeout=120,
        max_retries=2,
    )


def test_openai_compatible_provider_still_supported():
    settings = SimpleNamespace(
        LLM_PROVIDER="openai_compatible",
        LLM_API_KEY="remote-key",
        LLM_MODEL="remote-model",
        LLM_BASE_URL="https://example.test/v1",
    )

    with patch(
        "app.services.rag_service.ChatOpenAI"
    ) as llm_class:
        result = RAGService._create_llm(settings)

    assert result is llm_class.return_value
    llm_class.assert_called_once_with(
        model="remote-model",
        api_key="remote-key",
        base_url="https://example.test/v1",
        temperature=0,
        timeout=60,
        max_retries=2,
    )


def test_invalid_llm_provider_is_rejected():
    with pytest.raises(ValidationError, match="LLM_PROVIDER"):
        Settings(
            _env_file=None,
            LLM_PROVIDER="unknown",
        )
