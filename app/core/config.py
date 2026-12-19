
from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict




class Settings(BaseSettings):
    DEPLOYMENT_PROFILE: Literal[
        "local",
        "test",
        "staging",
        "production",
    ] = "local"
    APP_NAME: str = "KnowFlow API"
    APP_VERSION: str = "0.1.0"
    MAX_UPLOAD_SIZE_MB: int = 10
    UPLOAD_DIR: str = "data/uploads"
    FAISS_INDEX_DIR: str = "data/faiss_knowledge"
    EMBEDDING_MODEL_PATH: str = "./models/bge-small-zh-v1.5"
    EMBEDDING_DEVICE: str = "cpu"
    DEBUG: bool = False
    LLM_PROVIDER: str = "ollama"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "deepseek-flash"
    LLM_BASE_URL: str | None = 'https://api.deepseek.com'
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434/v1"
    OLLAMA_MODEL: str = "qwen3:1.7b"
    OLLAMA_API_KEY: str = "ollama"
    OLLAMA_TIMEOUT_SECONDS: int = 120
    DATABASE_URL: str | None = None
    REDIS_URL: str | None = None
    REDIS_CACHE_TTL: int = 300
    RETRIEVAL_STRATEGY: str = "dense"
    RETRIEVAL_DENSE_K: int = 10
    RETRIEVAL_BM25_K: int = 10
    RETRIEVAL_FINAL_K: int = 3
    RETRIEVAL_RRF_K: int = 60
    RERANK_ENABLED: bool = False
    RERANKER_MODEL_PATH: str | None = "models/bge-reranker-base"
    RERANKER_DEVICE: str = "cpu"
    CONVERSATION_ENABLED: bool = True
    CONVERSATION_TTL_SECONDS: int = 86400
    CONVERSATION_MAX_TURNS: int = 6
    CONVERSATION_KEEP_RECENT_TURNS: int = 4
    CONVERSATION_MAX_TOKENS: int = 4000
    CONVERSATION_SUMMARY_MAX_CHARS: int = 1500
    OBSERVABILITY_ENABLED: bool = True
    OBSERVABILITY_MAX_RECENT_TRACES: int = 200
    OBSERVABILITY_MAX_SPANS_PER_TRACE: int = 100
    OBSERVABILITY_EXCLUDED_PATHS: str = (
        "/health,/metrics,/docs,/redoc,/openapi.json"
    )
    # 可选 Neo4j 知识图谱；默认关闭，未安装 Neo4j 时不影响主链路启动。
    NEO4J_ENABLED: bool = False
    NEO4J_URI: str = "bolt://127.0.0.1:7687"
    NEO4J_USERNAME: str = "neo4j"
    NEO4J_PASSWORD: str = ""
    NEO4J_DATABASE: str = "neo4j"
    GRAPH_MAX_INDEX_CHUNKS: int = 200
    LLM_INPUT_COST_PER_MILLION_TOKENS: float = 0.0
    LLM_OUTPUT_COST_PER_MILLION_TOKENS: float = 0.0
    TOOL_WRITE_ENABLED: bool = True
    TOOL_ALLOWED_ROLES: str = "admin,editor"
    TOOL_CONFIRMATION_TTL_SECONDS: int = 300
    TOOL_OPERATION_TTL_SECONDS: int = 3600
    TOOL_AUDIT_MAX_EVENTS: int = 1000
    TOOL_MAX_OPERATIONS: int = 1000
    TRUSTED_PROXY_AUTH_HEADERS: bool = False

    JWT_SECRET_KEY: str = ""
    JWT_ISSUER: str = "knowflow"
    JWT_AUDIENCE: str = "knowflow-api"
    JWT_ACCESS_MINUTES: int = 30
    # 逗号分隔的允许来源；本地 Vite 默认值已包含。
    CORS_ORIGINS: str = (
        "http://localhost:5173,http://127.0.0.1:5173"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("RETRIEVAL_STRATEGY")
    @classmethod
    def validate_retrieval_strategy(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"dense", "hybrid"}:
            raise ValueError(
                "RETRIEVAL_STRATEGY 只支持 dense 或 hybrid"
            )
        return normalized

    @field_validator("LLM_PROVIDER")
    @classmethod
    def validate_llm_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"ollama", "openai_compatible"}:
            raise ValueError(
                "LLM_PROVIDER 只支持 ollama 或 "
                "openai_compatible"
            )
        return normalized


@lru_cache
def get_settings() -> Settings:
    return Settings()
