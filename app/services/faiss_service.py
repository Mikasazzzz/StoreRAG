'''
创建索引 追加索引 保存索引 向量匹配 删除索引 清除索引历史版本
'''

import logging
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from langchain_core.documents import Document
from langchain_community.vectorstores import FAISS

from app.core.index_lock import faiss_index_lock
from app.services.embedding_service import EmbeddingService

import os
import uuid
import shutil

import time

from app.services.cache_service import CacheService

logger = logging.getLogger(__name__)

import hashlib


@dataclass(frozen=True)
class IndexSnapshot:
    """索引版本及其全部 Chunk 的一致性快照。"""

    version: str | None
    documents: tuple[Document, ...]


class FAISSService:

    def __init__(
        self,
        index_dir="data/faiss_index",
        embedding_service=None,
        cache_service: CacheService | None = None,
    ):

        # 外部提供了 EmbeddingService，就使用它
        if embedding_service is not None:
            self.embedding_service = embedding_service

        # 没有提供，就自己创建
        else:
            self.embedding_service = EmbeddingService()

        self.index_dir = Path(index_dir)
        self.vector_store = None
        self._index_signature = None
        self.cache_service = cache_service
        # 这个属性是来判断索引是否发生可变化（比如磁盘里面新增或删除了某些索引）
        # 比较磁盘索引文件的最后修改时间和文件大小，来判断索引有没有发生变化

    def has_index(self) -> bool:
        """判断当前是否存在完整索引。"""
    
        with faiss_index_lock:
            current_file = self.index_dir / "CURRENT"
    
            # 新版索引：CURRENT 存在就必须检查其指向的版本
            if current_file.exists():
                if not current_file.is_file():
                    raise RuntimeError("CURRENT 不是普通文件")
    
                active_dir = self._get_active_index_dir()
    
                if not (
                    (active_dir / "index.faiss").is_file()
                    and (active_dir / "index.pkl").is_file()
                ):
                    raise RuntimeError("当前 FAISS 索引版本不完整")
    
                return True
    
            # 兼容旧版索引
            faiss_file = self.index_dir / "index.faiss"
            pkl_file = self.index_dir / "index.pkl"
    
            if faiss_file.is_file() and pkl_file.is_file():
                return True
    
            if faiss_file.exists() or pkl_file.exists():
                raise RuntimeError("旧版 FAISS 索引文件不完整")
    
            return False
    
    def _get_index_signature(self):
        active_dir = self._get_active_index_dir()
    
        faiss_path = active_dir / "index.faiss"
        pkl_path = active_dir / "index.pkl"
    
        if not faiss_path.is_file() or not pkl_path.is_file():
            return None
    
        return (
            str(active_dir),
            (faiss_path.stat().st_mtime_ns, faiss_path.stat().st_size),
            (pkl_path.stat().st_mtime_ns, pkl_path.stat().st_size),
        )

    def get_current_index_version(self) -> str | None:
        """返回当前有效索引版本；旧版索引使用文件签名生成版本。"""

        with faiss_index_lock:
            return self._get_current_index_version_unlocked()

    def _get_current_index_version_unlocked(self) -> str | None:
        """调用方持有 RLock 时读取当前索引版本。"""

        current_file = self.index_dir / "CURRENT"

        if current_file.is_file():
            version = current_file.read_text(
                encoding="utf-8",
            ).strip()

            if not version:
                raise RuntimeError("FAISS CURRENT 内容为空")

            return version

        signature = self._get_index_signature()
        if signature is None:
            return None

        signature_hash = hashlib.sha256(
            repr(signature).encode("utf-8")
        ).hexdigest()
        return f"legacy:{signature_hash}"

    def get_index_snapshot(self) -> IndexSnapshot:
        """
        返回FAISS里面存储的chunk副本（防止FAISS内部保存的数据被修改）
        """

        with faiss_index_lock:
            if not self.has_index():
                return IndexSnapshot(
                    version=None,
                    documents=(),
                )

            self.load_index()
            version = self._get_current_index_version_unlocked()
            documents = tuple(
                Document(
                    page_content=document.page_content,
                    metadata=deepcopy(document.metadata),
                )
                for document in (
                    self.vector_store.docstore._dict.values()
                )
            )

            return IndexSnapshot(
                version=version,
                documents=documents,
            )

    def build_index(self, chunks: list[Document]) -> None:
        """创建全新的向量索引。"""

        if not chunks:
            raise ValueError("Chunks 不能为空")

        with faiss_index_lock:
            texts = [chunk.page_content for chunk in chunks]
            vectors = self.embedding_service.embed_documents(chunks)

            if len(vectors) != len(chunks):
                raise ValueError("Chunk 与向量数量不一致")

            dimensions = {len(vector) for vector in vectors}
            if len(dimensions) != 1 or 0 in dimensions:
                raise ValueError("向量维度异常")

            text_embeddings = list(zip(texts, vectors))
            metadatas = [chunk.metadata for chunk in chunks]

            # 注意：此方法会创建新索引，替换内存中的旧索引
            self.vector_store = FAISS.from_embeddings(
                text_embeddings=text_embeddings,
                embedding=self.embedding_service.model,
                metadatas=metadatas,
            )
            self._index_signature = None

    def add_chunks(self, chunks: list[Document]) -> None:
        """给已有索引追加文档，不覆盖其他文档。"""

        if not chunks:
            raise ValueError("没有可添加的 Chunk")

        with faiss_index_lock:
            if self.vector_store is None:
                # 当前还没有索引，直接创建
                self.build_index(chunks)
                return

            # 检查新数据的向量维度是否兼容
            vectors = self.embedding_service.embed_documents(chunks)

            if len(vectors) != len(chunks):
                raise ValueError("Chunk 与向量数量不一致")

            if any(
                len(vector) != self.vector_store.index.d
                for vector in vectors
            ):
                raise ValueError("新向量与已有索引维度不一致")

            # 将新 Chunk 追加到已有索引
            self.vector_store.add_embeddings(
                text_embeddings=list(zip(
                    [chunk.page_content for chunk in chunks],
                    vectors,
                )),
                metadatas=[chunk.metadata for chunk in chunks],
            )
            self._index_signature = None

    # 保存的新的索引单独写到一个目录下面
    def save_index(self) -> None:
        """保存新版本，并原子发布 CURRENT。"""
    
        with faiss_index_lock:
            if self.vector_store is None:
                raise ValueError("没有可保存的索引")
    
            version = uuid.uuid4().hex
    
            versions_dir = self.index_dir / "versions"
            version_dir = versions_dir / version
    
            versions_dir.mkdir(parents=True, exist_ok=True)
    
            temp_current = self.index_dir / f"CURRENT.{version}.tmp"
    
            published = False
    
            try:
                # 1. 保存新版本
                self.vector_store.save_local(str(version_dir))
    
                faiss_file = version_dir / "index.faiss"
                pkl_file = version_dir / "index.pkl"
    
                # 2. 检查文件
                if not faiss_file.is_file() or not pkl_file.is_file():
                    raise RuntimeError("FAISS 新版本文件不完整")
    
                # 3. 发布之前，先计算新版本签名
                faiss_stat = faiss_file.stat()
                pkl_stat = pkl_file.stat()
    
                new_signature = (
                    str(version_dir),
                    (faiss_stat.st_mtime_ns, faiss_stat.st_size),
                    (pkl_stat.st_mtime_ns, pkl_stat.st_size),
                )
    
                # 4. 写入临时 CURRENT
                temp_current.write_text(
                    version,
                    encoding="utf-8",
                )
    
                # 5. 原子切换到新版本
                os.replace(
                    temp_current,
                    self.index_dir / "CURRENT",
                )
    
                published = True
    
                # 6. 更新缓存签名
                self._index_signature = new_signature
    
            except Exception:
                # 只有未发布的版本才允许删除
                if not published:
                    shutil.rmtree(
                        version_dir,
                        ignore_errors=True,
                    )
    
                temp_current.unlink(missing_ok=True)
    
                raise

    def load_index(self):
        with faiss_index_lock:
            # 1. 获取当前磁盘文件信息
            signature = self._get_index_signature()

            # 2. 检查索引文件是否存在
            if signature is None:
                raise FileNotFoundError("FAISS 索引文件不存在或不完整")

            # 3. 内存索引有尚未落盘的改动时，不能重新加载旧磁盘版本
            if (
                self.vector_store is not None
                and self._index_signature is None
            ):
                return

            # 4. 如果索引已经加载，且文件没有变化，直接复用
            if (
                self.vector_store is not None
                and self._index_signature == signature
            ):
                logger.debug("复用内存中的 FAISS 索引")
                return

            # 5. 首次加载，或者检测到磁盘索引变化
            logger.info("从磁盘加载 FAISS 索引")

            active_dir = self._get_active_index_dir()

            vector_store = FAISS.load_local(
                str(active_dir),
                embeddings=self.embedding_service.model,
                allow_dangerous_deserialization=True,
            )

            # 6. 保留原有的维度验证
            if vector_store.index.d != 512:
                raise ValueError("FAISS 索引向量维度不匹配")

            # 7. 成功后再替换旧索引
            self.vector_store = vector_store
            self._index_signature = signature

    # 根据用户问题找到相关的chunks
    def delete_document(self, document_id: str) -> int:
        """删除指定文档的全部 Chunk 和向量。"""
    
        with faiss_index_lock:
    
            # 1. 加载当前最新版本
            self.load_index()
    
            # 2. 找到属于该文档的 docstore ID
            ids_to_delete = [
                docstore_id
                for docstore_id, doc in self.vector_store.docstore._dict.items()
                if doc.metadata.get("document_id") == document_id
            ]
    
            # 3. 没有找到，直接返回
            if not ids_to_delete:
                return 0
    
            try:
                # 4. 删除内存中的向量和 Document
                self.vector_store.delete(ids=ids_to_delete)
    
                # 5. 保存新版本的 FAISS 索引
                self.save_index()
    
            except Exception:
                # 6. 丢弃可能被修改的内存索引
                self.vector_store = None
                self._index_signature = None
    
                # 7. 从 CURRENT 指向的版本尝试恢复
                try:
                    self.load_index()
                except Exception:
                    self.vector_store = None
                    self._index_signature = None
    
                # 保留原始异常
                raise
    
            return len(ids_to_delete)
     
    def _search_without_cache(
        self,
        query: str,
        k: int = 3,
    ) -> list[tuple[Document, float]]:
    
        with faiss_index_lock:
    
            # 检查是否需要从磁盘刷新索引
            if self.has_index():
                self.load_index()
    
            if self.vector_store is None:
                raise ValueError("请先创建或加载 FAISS 索引")
    
            query_vector = self.embedding_service.embed_query(query)
    
            return self.vector_store.similarity_search_with_score_by_vector(
                embedding=query_vector,
                k=k,
            )

    def search(
    self,
    query: str,
    k: int = 3,
   ):
        with faiss_index_lock:
    
            # 1. 没有启用缓存，直接检索
            if (
                self.cache_service is None
                or self.cache_service.client is None
            ):
                return self._search_without_cache(
                    query,
                    k,
                )
    
            # 2. 确认索引存在，并加载当前版本
            if not self.has_index():
                return self._search_without_cache(
                    query,
                    k,
                )
    
            self.load_index()
    
            # 3. 生成缓存 Key
            cache_key = self._build_search_cache_key(
                query,
                k,
            )
    
            # 4. 尝试读取缓存
            if cache_key is not None:
    
                cached_results = self.cache_service.get(
                    cache_key
                )
    
                if cached_results is not None:
                    logger.debug("检索缓存命中")
                    return self._deserialize_search_results(
                        cached_results
                    )
    
            # 5. 缓存未命中，执行原来的检索
            results = self._search_without_cache(
                query,
                k,
            )
    
            # 6. 将检索结果写入 Redis
            if cache_key is not None:
    
                self.cache_service.set(
                    cache_key,
                    self._serialize_search_results(results),
                )
    
            return results

    def search_authorized(
        self,
        query: str,
        k: int,
        *,
        allowed_document_ids: frozenset[str],
    ) -> list[tuple[Document, float]]:
        """只召回 ACL 授权的文档 Chunk，不读写旧的全局搜索缓存。

        当前全局 FAISS 索引按距离搜索。LangChain 的 metadata filter
        在向量检索候选上生效，因此 fetch_k 设置为全部向量数量，
        避免先取全局 Top-K 再过滤造成有权限结果召回不足。

        正确但可能较慢：大语料应进一步改为组织级索引或 FAISS
        IDSelector，不应长期使用全量 fetch_k。
        """

        if k < 1:
            raise ValueError("检索 k 必须大于 0")
        if not isinstance(allowed_document_ids, frozenset):
            raise PermissionError("FAISS 缺少可信文档范围")
        if not allowed_document_ids:
            return []

        with faiss_index_lock:
            if not self.has_index():
                return []

            self.load_index()
            if self.vector_store is None:
                return []

            count = int(self.vector_store.index.ntotal)
            if count <= 0:
                return []

            # 必须校验实际 metadata，不能信任客户端的文档 ID。
            def permitted(metadata: dict) -> bool:
                return (
                    isinstance(metadata, dict)
                    and str(metadata.get("document_id") or "")
                    in allowed_document_ids
                )

            vector = self.embedding_service.embed_query(query)
            candidates = (
                self.vector_store.similarity_search_with_score_by_vector(
                    embedding=vector,
                    k=k,
                    filter=permitted,
                    fetch_k=count,
                )
            )

            # 第二道检查：即使向量库的 filter 行为变化也不泄露结果。
            return [
                (document, float(score))
                for document, score in candidates
                if permitted(document.metadata)
            ][:k]

    @staticmethod
    def _serialize_search_results(
        results: list[tuple[Document, float]],
    ) -> list[dict]:
        """把 FAISS 检索结果转换成可写入 Redis 的 JSON 数据。"""

        return [
            {
                "page_content": document.page_content,
                "metadata": document.metadata,
                "score": float(score),
            }
            for document, score in results
        ]

    @staticmethod
    def _deserialize_search_results(
        cached_results: list[dict],
    ) -> list[tuple[Document, float]]:
        """把 Redis 中的 JSON 数据还原为 LangChain Document。"""

        return [
            (
                Document(
                    page_content=item["page_content"],
                    metadata=item.get("metadata", {}),
                ),
                float(item["score"]),
            )
            for item in cached_results
        ]

    @property
    def index_size(self) -> int:
        """返回当前内存索引中的 Chunk 数量。"""

        with faiss_index_lock:
            if self.vector_store is None:
                return 0

            return self.vector_store.index.ntotal

    # 决定当前应该从哪个目录读取 FAISS
    def _get_active_index_dir(self) -> Path:
        current_file = self.index_dir / "CURRENT"
    
        # 新版本索引
        if current_file.is_file():
            version = current_file.read_text(
                encoding="utf-8"
            ).strip()
    
            if (
                not version
                or "/" in version
                or "\\" in version
                or version in {".", ".."}
            ):
                raise RuntimeError("FAISS CURRENT 内容无效")
    
            return self.index_dir / "versions" / version
    
        # 兼容原来的老索引目录
        return self.index_dir

    # 清除历史版本的faiss索引
    def cleanup_old_versions(
    self,
    keep_last: int = 3, # 至少保留三个历史版本
    min_age_seconds: int = 3600, # 创建或修改不到一小时的版本暂时不删除
) -> int:
        """
        清理旧索引版本，保留当前版本和最近版本。
        先找到当前使用的版本，根据修改时间对所有的版本进行排序，保护最近三个版本，删除其他版本
        
        """
    
        if keep_last < 1:
            raise ValueError("至少保留一个索引版本")
    
        if min_age_seconds < 0:
            raise ValueError("min_age_seconds 不能小于 0")
    
        with faiss_index_lock:
    
            current_file = self.index_dir / "CURRENT"
            versions_dir = self.index_dir / "versions"
    
            # 旧格式索引没有 CURRENT，不执行清理
            if not current_file.is_file():
                return 0
    
            if not versions_dir.is_dir():
                raise RuntimeError("FAISS 版本目录不存在")
    
            # 1. 获取当前正在使用的版本
            current_version = current_file.read_text(
                encoding="utf-8"
            ).strip()
    
            # 2. 获取版本目录
            versions = [
                path
                for path in versions_dir.iterdir()
                if (
                    path.is_dir()
                    and not path.is_symlink()
                    and len(path.name) == 32
                    and all(c in "0123456789abcdef" for c in path.name)
                )
            ]
    
            current_dir = versions_dir / current_version
    
            if not current_dir in versions:
                raise RuntimeError("当前 FAISS 版本不存在")
    
            # 3. 按目录修改时间排序，新的排前面
            versions.sort(
                key=lambda path: path.stat().st_mtime_ns,
                reverse=True,
            )
    
            # 4. 必须保留 CURRENT 以及最近的版本
            protected = {current_dir}
    
            for path in versions:
                if len(protected) >= keep_last:
                    break
                protected.add(path)
    
            # 5. 删除未受保护且已经足够旧的版本
            deleted_count = 0
            now = time.time()
    
            for path in versions:
                if path in protected:
                    continue
    
                age_seconds = now - path.stat().st_mtime
    
                if age_seconds < min_age_seconds:
                    continue
    
                shutil.rmtree(path) #  删除指定目录及目录下的所有文件
                deleted_count += 1
    
            return deleted_count

    # 找到FAISS里面确定docuemnt_id的每一个chunks的id
    def get_document_chunk_ids(
    self,
    document_id: str,
    ) -> list[str]:
        """获取指定文档在当前 FAISS 索引中的全部 Chunk ID。"""
    
        with faiss_index_lock:
    
            if not self.has_index():
                return []
    
            self.load_index()
    
            return [
                doc.metadata.get("chunk_id")
                for doc in self.vector_store.docstore._dict.values()
                if doc.metadata.get("document_id") == document_id
            ]
    
    # 找到某个文档的所有chunks
    def get_document_chunks(self, document_id: str) -> list[dict]:

        """获取指定文档的全部 Chunk 内容与元数据。"""

        with faiss_index_lock:

            if not self.has_index():
                return []

            self.load_index()

            chunks = []

            for doc in self.vector_store.docstore._dict.values():

                if doc.metadata.get("document_id") != document_id:
                    continue

                chunks.append({
                    "chunk_id": doc.metadata.get("chunk_id"),
                    "content": doc.page_content,
                    "metadata": doc.metadata.copy(),
                })

            # 按 Chunk 原本的顺序排列
            chunks.sort(
                key=lambda item: item["metadata"].get("chunk_index", 0)
            )

            return chunks

    # 创建Redis的Key 包括query,topK,索引版本
    def _build_search_cache_key(
    self,
    query: str,
    top_k: int,
    ) -> str | None:

        current_file = self.index_dir / "CURRENT"

        if not current_file.is_file():
            return None

        index_version = current_file.read_text(
            encoding="utf-8"
        ).strip()

        if not index_version:
            return None

        query_hash = hashlib.sha256(
            query.encode("utf-8")
        ).hexdigest()

        return (
            f"rag:search:v2:"
            f"{index_version}:"
            f"{query_hash}:"
            f"{top_k}"
        )

