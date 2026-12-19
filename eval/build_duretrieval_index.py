
import json
from pathlib import Path

from langchain_core.documents import Document

from app.services.embedding_service import EmbeddingService
from app.services.faiss_service import FAISSService


ROOT = Path(__file__).resolve().parents[1]

SAMPLE_DIR = (
    ROOT / "data" / "benchmarks" / "duretrieval" / "sample"
)

INDEX_DIR = (
    ROOT / "data" / "benchmarks" / "duretrieval" / "faiss_index"
)

BATCH_SIZE = 128


def load_corpus():
    corpus_path = SAMPLE_DIR / "corpus.jsonl"

    with corpus_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue

            item = json.loads(line)

            yield Document(
                page_content=item["text"],
                metadata={
                    "corpus_id": str(item["corpus_id"])
                }
            )


def main():
    # 避免意外覆盖已有实验索引
    if INDEX_DIR.exists() and any(INDEX_DIR.iterdir()):
        raise RuntimeError(
            f"索引目录已有数据：{INDEX_DIR}\n"
            "为防止重复添加，请先检查或备份现有索引。"
        )

    # 1. 加载现有 Embedding 模型
    embedding_service = EmbeddingService()

    # 2. 初始化独立的 FAISS
    faiss_service = FAISSService(
        index_dir=str(INDEX_DIR),
        embedding_service=embedding_service
    )

    batch = []
    total = 0
    seen_ids = set()

    # 3. 逐条读取 Corpus
    for doc in load_corpus():
        corpus_id = doc.metadata["corpus_id"]

        if corpus_id in seen_ids:
            raise ValueError(
                f"发现重复 corpus_id: {corpus_id}"
            )

        seen_ids.add(corpus_id)
        batch.append(doc)

        # 4. 分批向量化并添加索引
        if len(batch) >= BATCH_SIZE:
            faiss_service.add_chunks(batch)

            total += len(batch)
            print(f"已处理 {total} 条 Corpus")

            batch = []

    # 5. 处理剩余数据
    if batch:
        faiss_service.add_chunks(batch)
        total += len(batch)

    if total == 0:
        raise RuntimeError("Corpus 为空，无法构建索引")

    # 6. 最后统一保存索引
    faiss_service.save_index()

    print("\n===== FAISS 索引构建完成 =====")
    print(f"Corpus 数量: {total}")
    print(f"索引目录: {INDEX_DIR}")
    print(
        "索引版本:",
        faiss_service.get_current_index_version()
    )


if __name__ == "__main__":
    main()