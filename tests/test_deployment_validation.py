"""部署档位前置校验测试。

validate_deployment 负责在启动前拦截不安全的 staging/production
配置，是安全关键路径，必须有明确测试覆盖。
"""

import pytest

from app.core.config import Settings
from app.core.deployment import (
    DeploymentConfigurationError,
    validate_deployment,
)


def _settings(**overrides) -> Settings:
    """构造不读取 .env 的 Settings，避免受本地环境干扰。"""

    defaults = dict(
        DEPLOYMENT_PROFILE="production",
        DEBUG=False,
        DATABASE_URL="postgresql+psycopg://app:pw@db:5432/app",
        REDIS_URL="redis://redis:6379/0",
        LLM_PROVIDER="ollama",
        OLLAMA_BASE_URL="http://ollama:11434/v1",
        TOOL_WRITE_ENABLED=False,
        TRUSTED_PROXY_AUTH_HEADERS=False,
        UPLOAD_DIR="/app/data/uploads",
        FAISS_INDEX_DIR="/app/data/faiss",
    )
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def test_local_and_test_profiles_bypass_validation():
    """本地与测试档位允许全部开发式配置。"""

    settings = _settings(
        DEPLOYMENT_PROFILE="local",
        DEBUG=True,
        DATABASE_URL=None,
        REDIS_URL=None,
        OLLAMA_BASE_URL="http://127.0.0.1:11434/v1",
        UPLOAD_DIR="data/uploads",
    )
    # 不抛异常即通过
    validate_deployment(settings)


def test_valid_production_configuration_passes():
    """合规生产配置应通过校验。"""

    validate_deployment(_settings())


def test_production_rejects_debug_and_loopback_dependencies():
    """生产档位拒绝 DEBUG 与 loopback 数据库/Redis。"""

    settings = _settings(
        DEBUG=True,
        DATABASE_URL=(
            "postgresql+psycopg://app:pw@127.0.0.1:5432/app"
        ),
        REDIS_URL="redis://localhost:6379/0",
    )
    with pytest.raises(DeploymentConfigurationError) as exc:
        validate_deployment(settings)

    message = str(exc.value)
    assert "DEBUG=false" in message
    assert "DATABASE_URL" in message
    assert "REDIS_URL" in message


def test_production_requires_absolute_persistent_paths():
    """生产档位要求上传与索引目录为绝对路径。"""

    settings = _settings(
        UPLOAD_DIR="data/uploads",
        FAISS_INDEX_DIR="relative/faiss",
    )
    with pytest.raises(DeploymentConfigurationError) as exc:
        validate_deployment(settings)

    message = str(exc.value)
    assert "UPLOAD_DIR" in message
    assert "FAISS_INDEX_DIR" in message


def test_staging_rejects_loopback_ollama():
    """staging 档位禁止 OLLAMA_BASE_URL 指向本机 loopback。"""

    settings = _settings(
        DEPLOYMENT_PROFILE="staging",
        OLLAMA_BASE_URL="http://127.0.0.1:11434/v1",
    )
    with pytest.raises(DeploymentConfigurationError) as exc:
        validate_deployment(settings)

    assert "OLLAMA_BASE_URL" in str(exc.value)


def test_remote_llm_requires_full_credentials():
    """远程 LLM 必须配置 base URL、API key 与模型。"""

    settings = _settings(
        LLM_PROVIDER="openai_compatible",
        LLM_BASE_URL=None,
        LLM_API_KEY="",
        LLM_MODEL="",
    )
    with pytest.raises(DeploymentConfigurationError) as exc:
        validate_deployment(settings)

    assert "LLM_BASE_URL" in str(exc.value)


def test_write_tools_require_trusted_proxy_in_staging():
    """staging 开启写工具时必须启用可信鉴权代理头。"""

    settings = _settings(
        DEPLOYMENT_PROFILE="staging",
        TOOL_WRITE_ENABLED=True,
        TRUSTED_PROXY_AUTH_HEADERS=False,
    )
    with pytest.raises(DeploymentConfigurationError) as exc:
        validate_deployment(settings)

    assert "TRUSTED_PROXY_AUTH_HEADERS" in str(exc.value)
