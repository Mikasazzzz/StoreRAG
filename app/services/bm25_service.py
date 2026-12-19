"""构建 BM25 语料库，独立进行关键词召回"""

from dataclasses import dataclass
from threading import RLock

from langchain_core.documents import Document
from rank_bm25 import BM25Okapi

from app.services.faiss_service import IndexSnapshot
from app.services.query_utils import (
    TOKENIZER_VERSION,
    normalize_query,
    tokenize_text,
)


@dataclass(frozen=True)
class BM25Result:
    """BM25 召回的文档、分数和原始排名。"""

    document: Document
    score: float
    rank: int


class BM25Service:
    """使用 FAISS 当前索引的全部 Chunk 构建内存 BM25 语料库。"""

    def __init__(self):
        self.tokenizer_version = TOKENIZER_VERSION
        self._lock = RLock()
        self._version: str | None = None
        self._documents: tuple[Document, ...] = ()
        self._tokenized_documents: list[list[str]] = []
        self._bm25: BM25Okapi | None = None

    @property
    def index_version(self) -> str | None:
        """返回当前 BM25 语料库对应的索引版本。"""

        with self._lock:
            return self._version

    def _ensure_index(self, snapshot: IndexSnapshot) -> None:
        """版本未变化时复用 BM25，变化时整体重建语料库。"""

        if snapshot.version == self._version:
            return

        if snapshot.version is None or not snapshot.documents:
            self._version = snapshot.version
            self._documents = ()
            self._tokenized_documents = []
            self._bm25 = None
            return

        tokenized_documents = [
            tokenize_text(document.page_content)
            or ["<empty>"]
            for document in snapshot.documents
        ]

        self._version = snapshot.version
        self._documents = snapshot.documents
        self._tokenized_documents = tokenized_documents
        self._bm25 = BM25Okapi(tokenized_documents)

    def search(
        self,
        query: str,
        snapshot: IndexSnapshot | None,
        k: int = 10,
    ) -> list[BM25Result]:
        """执行 BM25 独立召回。"""

        if k < 1:
            raise ValueError("BM25 k 必须大于 0")

        normalized_query = normalize_query(query)
        if not normalized_query:
            return []

        query_tokens = tokenize_text(normalized_query)
        if not query_tokens:
            return []

        with self._lock:
            if snapshot is not None:
                self._ensure_index(snapshot)

            if (
                self._bm25 is None
                or not self._documents
                or not self._tokenized_documents
            ):
                return []

            # 算全部 Chunk 的 BM25 分数
            scores = self._bm25.get_scores(query_tokens)
            query_set = set(query_tokens)
            matched = []

            for index, document_tokens in enumerate(
                self._tokenized_documents
            ):
                # 关键词命中由 Token 交集判断，不能依赖 BM25 分数大于零。
                if not query_set.intersection(document_tokens):
                    continue

                matched.append((
                    self._documents[index],
                    float(scores[index]),
                ))

            # 对匹配结果进行排名
            matched.sort(
                key=lambda item: (
                    -item[1],
                    str(item[0].metadata.get("chunk_id") or ""),
                )
            )

            return [
                BM25Result(
                    document=document,
                    score=score,
                    rank=rank,
                )
                for rank, (document, score) in enumerate(
                    matched[:k],
                    start=1,
                )
            ]


    def search_authorized(
        self,
        query: str,
        snapshot: IndexSnapshot | None,
        k: int,
        *,
        allowed_document_ids: frozenset[str],
    ) -> list[BM25Result]:
        """只用 ACL 授权的 Chunk 建立局部 BM25 统计并排序。"""

        if k < 1:
            raise ValueError("BM25 k 必须大于 0")
        if not isinstance(allowed_document_ids, frozenset):
            raise PermissionError("BM25 缺少可信文档范围")
        if not allowed_document_ids:
            return []

        normalized_query = normalize_query(query)
        if not normalized_query:
            return []
        query_tokens = tokenize_text(normalized_query)
        if not query_tokens:
            return []
        query_set = set(query_tokens)

        with self._lock:
            if snapshot is not None:
                self._ensure_index(snapshot)

            selected = [
                (document, tokens)
                for document, tokens in zip(
                    self._documents,
                    self._tokenized_documents,
                )
                if str(document.metadata.get("document_id") or "")
                in allowed_document_ids
            ]

            if not selected:
                return []

            # 统计只来自有权限的语料，避免跨组织文档影响 BM25 IDF。
            local_bm25 = BM25Okapi([
                tokens for _, tokens in selected
            ])
            scores = local_bm25.get_scores(query_tokens)

            matched = []
            for (document, tokens), score in zip(selected, scores):
                if query_set.intersection(tokens):
                    matched.append((document, float(score)))

            matched.sort(
                key=lambda item: (
                    -item[1],
                    str(item[0].metadata.get("chunk_id") or ""),
                )
            )

            return [
                BM25Result(
                    document=document,
                    score=score,
                    rank=rank,
                )
                for rank, (document, score) in enumerate(
                    matched[:k],
                    start=1,
                )
            ]
