"""高级混合检索的数据结构。"""

import hashlib
from dataclasses import dataclass

from langchain_core.documents import Document


@dataclass
class HybridSearchResult:
    """保存双路召回、RRF 和可选重排的诊断信息。"""

    document: Document
    dense_score: float | None = None
    dense_rank: int | None = None
    bm25_score: float | None = None
    bm25_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None


def document_chunk_key(document: Document) -> str:
    """优先按 chunk_id 标识 Chunk，缺失时使用内容哈希兜底。"""

    chunk_id = document.metadata.get("chunk_id")
    if chunk_id:
        return str(chunk_id)

    return "content:" + hashlib.sha256(
        document.page_content.encode("utf-8")
    ).hexdigest()
