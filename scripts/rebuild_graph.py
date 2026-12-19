"""为 PostgreSQL 中已经成功索引的文档补建 Neo4j 图谱。"""

import logging
from pathlib import Path

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.document import Document
from app.services.document_pipeline import DocumentPipeline
from app.services.graph_store_service import GraphStoreService
from app.services.knowledge_extraction_service import (
    KnowledgeExtractionService,
)
from app.services.graph_index_service import GraphIndexService
from app.services.rag_service import RAGService


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def main():

    settings = get_settings()

    if not settings.NEO4J_ENABLED:
        raise RuntimeError(
            "请先设置 NEO4J_ENABLED=true"
        )

    store = GraphStoreService(
        uri=settings.NEO4J_URI,
        username=settings.NEO4J_USERNAME,
        password=settings.NEO4J_PASSWORD,
        database=settings.NEO4J_DATABASE,
    )

    try:
        store.initialize()

        llm = RAGService._create_llm(settings)

        extractor = KnowledgeExtractionService(llm)

        indexer = GraphIndexService(
            store=store,
            extractor=extractor,
            max_chunks=settings.GRAPH_MAX_INDEX_CHUNKS,
        )

        pipeline = DocumentPipeline()

        with SessionLocal() as db:
            documents = (
                db.query(Document)
                .filter(Document.status == "indexed")
                .all()
            )

        success = 0
        failed = 0

        for document in documents:

            file_path = Path(document.file_path)

            if not file_path.is_file():
                logger.warning(
                    "原始文件不存在，跳过：%s",
                    document.document_id,
                )
                failed += 1
                continue

            try:
                chunks = pipeline.process(
                    file_path,
                    document.document_id,
                )

                if not chunks:
                    raise ValueError("没有可用的 Chunk")

                indexer.index_document(
                    document.document_id,
                    chunks,
                )

                indexer.publish_document(
                    document.document_id,
                )

                success += 1

                logger.info(
                    "图谱补建完成：%s，Chunk 数：%s",
                    document.document_id,
                    len(chunks),
                )

            except Exception:
                failed += 1
                logger.exception(
                    "图谱补建失败：%s",
                    document.document_id,
                )

        logger.info(
            "图谱补建结束，成功 %s，失败 %s",
            success,
            failed,
        )

    finally:
        store.close()


if __name__ == "__main__":
    main()