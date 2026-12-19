
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = (
    ROOT / "data" / "benchmarks" / "duretrieval" / "sample"
)


def main():
    queries = pd.read_json(
        SAMPLE_DIR / "queries.jsonl",
        lines=True,
        dtype={"query_id": str}
    )

    corpus = pd.read_json(
        SAMPLE_DIR / "corpus.jsonl",
        lines=True,
        dtype={"corpus_id": str}
    )

    qrels = pd.read_json(
        SAMPLE_DIR / "qrels.jsonl",
        lines=True,
        dtype={
            "query_id": str,
            "corpus_id": str
        }
    )

    query_ids = set(queries["query_id"])
    corpus_ids = set(corpus["corpus_id"])

    # 1. 检查 Query ID 是否重复
    assert queries["query_id"].is_unique, (
        "存在重复 query_id"
    )

    # 2. 检查 Corpus ID 是否重复
    assert corpus["corpus_id"].is_unique, (
        "存在重复 corpus_id"
    )

    # 3. 检查 Qrels 中的 Query 是否存在
    missing_queries = (
        set(qrels["query_id"]) - query_ids
    )

    # 4. 检查 Qrels 中的正确文档是否存在
    missing_documents = (
        set(qrels["corpus_id"]) - corpus_ids
    )

    # 5. 检查每个问题是否都有正确文档
    questions_with_answers = set(
        qrels["query_id"]
    )

    questions_without_answers = (
        query_ids - questions_with_answers
    )

    print("===== DuRetrieval 数据完整性检查 =====")
    print(f"Query 数量: {len(queries)}")
    print(f"Corpus 数量: {len(corpus)}")
    print(f"Qrels 数量: {len(qrels)}")
    print(f"缺失 Query: {len(missing_queries)}")
    print(f"缺失正确文档: {len(missing_documents)}")
    print(
        f"没有正确文档的问题: "
        f"{len(questions_without_answers)}"
    )

    assert not missing_queries, "存在无效 Query 引用"
    assert not missing_documents, "存在无效 Corpus 引用"
    assert not questions_without_answers, (
        "存在没有正例的问题"
    )

    print("数据关联完整性检查通过")


if __name__ == "__main__":
    main()
