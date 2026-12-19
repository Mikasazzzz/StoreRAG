"""部署档位的前置校验。

配置在加载模型和连接外部服务前完成检查，避免把开发配置或演示身份直接
部署到 staging/production。
"""

from urllib.parse import urlparse


class DeploymentConfigurationError(ValueError):
    """当前部署档位缺少必要配置或使用了不安全的开发值。"""


def _hostname(url: str | None) -> str | None:
    if not url:
        return None
    return urlparse(url).hostname


def _is_loopback(host: str | None) -> bool:
    return host in {
        "localhost",
        "127.0.0.1",
        "::1",
    }


def validate_deployment(settings) -> None:
    """校验 staging/production 的持久化、依赖和身份边界。"""

    profile = settings.DEPLOYMENT_PROFILE
    if profile in {"local", "test"}:
        return

    errors = []

    if settings.DEBUG:
        errors.append("staging/production 必须设置 DEBUG=false")

    database_host = _hostname(settings.DATABASE_URL)
    if not settings.DATABASE_URL:
        errors.append("必须配置 DATABASE_URL")
    elif profile == "production" and _is_loopback(database_host):
        errors.append(
            "production 的 DATABASE_URL 不能指向 loopback"
        )

    redis_host = _hostname(settings.REDIS_URL)
    if not settings.REDIS_URL:
        errors.append("必须配置 REDIS_URL")
    elif profile == "production" and _is_loopback(redis_host):
        errors.append(
            "production 的 REDIS_URL 不能指向 loopback"
        )

    if settings.LLM_PROVIDER == "ollama":
        ollama_host = _hostname(settings.OLLAMA_BASE_URL)
        if not settings.OLLAMA_BASE_URL:
            errors.append("必须配置 OLLAMA_BASE_URL")
        elif _is_loopback(ollama_host):
            errors.append(
                "staging/production 的 OLLAMA_BASE_URL 不能指向"
                "当前容器 loopback"
            )
    elif (
        not settings.LLM_BASE_URL
        or not settings.LLM_API_KEY
        or not settings.LLM_MODEL
    ):
        errors.append(
            "远程 LLM 必须配置 LLM_BASE_URL、"
            "LLM_API_KEY 和 LLM_MODEL"
        )

    if (
        settings.TOOL_WRITE_ENABLED
        and not settings.TRUSTED_PROXY_AUTH_HEADERS
    ):
        errors.append(
            "staging/production 开启写工具时，必须由可信鉴权代理"
            "注入身份，并设置 TRUSTED_PROXY_AUTH_HEADERS=true"
        )

    if profile == "production":
        for field_name in (
            "UPLOAD_DIR",
            "FAISS_INDEX_DIR",
        ):
            value = getattr(settings, field_name)
            if not value or not value.startswith("/"):
                errors.append(
                    f"production 的 {field_name} 必须是绝对路径"
                )

    if errors:
        raise DeploymentConfigurationError(
            "部署配置错误：\n- " + "\n- ".join(errors)
        )
