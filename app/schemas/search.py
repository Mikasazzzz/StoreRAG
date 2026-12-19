from typing import Literal

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    """混合检索请求参数。"""

    query: str = Field(
        min_length=1,
        max_length=2000,
        description="用户输入的问题",
    )
    strategy: Literal["dense", "bm25", "hybrid"] | None = Field(
        default=None,
        description="检索策略；留空时使用服务配置",
    )
    dense_k: int = Field(
        default=10,
        ge=1,
        le=100,
        description="FAISS 独立召回数量",
    )
    bm25_k: int = Field(
        default=10,
        ge=1,
        le=100,
        description="BM25 独立召回数量",
    )
    top_k: int = Field(
        default=3,
        ge=1,
        le=20,
        description="RRF 和重排后的最终返回数量",
    )
    rrf_k: int = Field(
        default=60,
        ge=1,
        description="RRF 排名平滑参数",
    )
    rerank: bool | None = Field(
        default=None,
        description="是否重排；留空时使用服务配置",
    )
