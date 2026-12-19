"""在应用启动前校验本地/预发布/生产部署配置。"""

from app.core.config import get_settings
from app.core.deployment import (
    DeploymentConfigurationError,
    validate_deployment,
)


def main() -> int:
    settings = get_settings()
    try:
        validate_deployment(settings)
    except DeploymentConfigurationError as exc:
        print(str(exc))
        return 1

    print(
        "部署配置校验通过:",
        {
            "profile": settings.DEPLOYMENT_PROFILE,
            "llm_provider": settings.LLM_PROVIDER,
            "observability": settings.OBSERVABILITY_ENABLED,
            "controlled_tools": settings.TOOL_WRITE_ENABLED,
            "trusted_proxy_auth": (
                settings.TRUSTED_PROXY_AUTH_HEADERS
            ),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
