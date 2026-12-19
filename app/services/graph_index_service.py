"""KnowFlow Neo4j 图入库：组织归属必须来自可信 PostgreSQL。"""

from __future__ import annotations

from typing import Callable

from app.services.graph_store_service import entity_key, fact_id


class GraphIndexService:
    def __init__(
        self,
        store,
        extractor,
        max_chunks: int = 300,
        *,
        resolve_document_organization: Callable[[str], str] | None = None,
    ):
        self.store = store
        self.extractor = extractor
        self.max_chunks = max_chunks
        self.resolve_document_organization = resolve_document_organization

    def index_document(
        self,
        document_id: str,
        chunks: list,
    ) -> None:
        """组织归属和 FACT 的 Chunk 关联同时落到 Neo4j。"""

        if self.resolve_document_organization is None:
            raise RuntimeError(
                "GraphIndexService 缺少 PostgreSQL 组织归属解析器，"
                "禁止无组织入图"
            )
        if not isinstance(document_id, str) or not document_id:
            raise ValueError("document_id 不能为空")
        if len(chunks) > self.max_chunks:
            raise ValueError(
                f"文档超过图谱单次入库上限 {self.max_chunks} 个 Chunk"
            )

        organization_id = self.resolve_document_organization(document_id)
        if not isinstance(organization_id, str) or not organization_id.strip():
            raise RuntimeError(
                "PostgreSQL 中该文档无可信组织归属，禁止入图"
            )

        chunk_rows: list[dict] = []
        fact_rows: list[dict] = []
        seen_chunk_ids: set[str] = set()

        for chunk in chunks:
            metadata = chunk.metadata
            if str(metadata.get("document_id") or "") != document_id:
                raise ValueError("Chunk 与待入库的 document_id 不一致")

            chunk_id = str(metadata.get("chunk_id") or "")
            if not chunk_id or chunk_id in seen_chunk_ids:
                raise ValueError("Chunk ID 缺失或重复")
            seen_chunk_ids.add(chunk_id)

            chunk_rows.append({
                "id": chunk_id,
                "text": chunk.page_content,
                "source": str(metadata.get("source") or ""),
                "page_number": metadata.get("page_number"),
            })

            facts = self.extractor.extract(chunk.page_content)
            for fact in facts:
                subject = str(fact["subject"]).strip()
                predicate = str(fact["predicate"]).strip()
                object_name = str(fact["object"]).strip()
                if not subject or not predicate or not object_name:
                    continue

                fact_rows.append({
                    "id": fact_id(
                        document_id, chunk_id,
                        subject, predicate, object_name,
                    ),
                    "chunk_id": chunk_id,
                    "subject": subject,
                    "subject_key": entity_key(subject),
                    "predicate": predicate,
                    "object": object_name,
                    "object_key": entity_key(object_name),
                })

        self.store.replace_document(
            document_id,
            chunk_rows,
            fact_rows,
            organization_id=organization_id,
        )
        # 新建图谱仍保持 ready=false，直到 FAISS / PostgreSQL 完成后发布。

    def publish_document(self, document_id: str) -> None:
        self.store.set_ready(document_id, True)

    def delete_document(self, document_id: str) -> None:
        self.store.delete_document(document_id)
