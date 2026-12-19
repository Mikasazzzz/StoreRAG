
import json
import random
from pathlib import Path

import pandas as pd


# 项目根目录
ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = ROOT / "data" / "benchmarks" / "duretrieval"
RAW_DIR = DATA_DIR / "raw" / "data"
QRELS_DIR = DATA_DIR / "qrels" / "data"
OUTPUT_DIR = DATA_DIR / "sample"

# 实验参数
QUERY_COUNT = 200
CORPUS_COUNT = 10000
SEED = 42


def read_parquet(directory, pattern):
    files = list(directory.glob(pattern))

    if len(files) != 1:
        raise RuntimeError(
            f"预期找到 1 个文件，实际找到 {len(files)} 个："
            f"{directory / pattern}"
        )

    return pd.read_parquet(files[0])


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 读取官方数据
    corpus = read_parquet(RAW_DIR, "corpus-*.parquet")
    queries = read_parquet(RAW_DIR, "queries-*.parquet")
    qrels = read_parquet(QRELS_DIR, "dev-*.parquet")

    # 2. 统一字段名，便于后续处理
    # 官方结构：corpus(id, text)
    # queries(id, text)
    # qrels(qid, pid, score)
    corpus = corpus.rename(columns={
        "id": "corpus_id"
    })
    queries = queries.rename(columns={
        "id": "query_id",
        "text": "query"
    })
    qrels = qrels.rename(columns={
        "qid": "query_id",
        "pid": "corpus_id"
    })

    for name, df, columns in [
        ("corpus", corpus, {"corpus_id", "text"}),
        ("queries", queries, {"query_id", "query"}),
        ("qrels", qrels, {"query_id", "corpus_id", "score"}),
    ]:
        missing = columns - set(df.columns)
        if missing:
            raise ValueError(f"{name} 缺少字段：{missing}")

    # 防止因重复 ID 造成评估歧义
    assert corpus["corpus_id"].is_unique
    assert queries["query_id"].is_unique

    corpus_ids = set(corpus["corpus_id"])
    query_ids = set(queries["query_id"])

    # 只使用有效的正例标注
    qrels = qrels[qrels["score"] > 0].copy()

    # 3. 筛选正确文档完整存在的 Query
    valid_qrels = qrels[
        qrels["query_id"].isin(query_ids)
        & qrels["corpus_id"].isin(corpus_ids)
    ]

    all_positive_counts = (
        qrels.groupby("query_id")["corpus_id"].nunique()
    )
    valid_positive_counts = (
        valid_qrels.groupby("query_id")["corpus_id"].nunique()
    )

    eligible_ids = [
        qid for qid, count in valid_positive_counts.items()
        if count == all_positive_counts[qid]
    ]

    if len(eligible_ids) < QUERY_COUNT:
        raise ValueError(
            f"可用 Query 只有 {len(eligible_ids)} 条"
        )

    # 固定随机种子，保证实验可复现
    rng = random.Random(SEED)
    selected_query_ids = rng.sample(
        sorted(eligible_ids),
        QUERY_COUNT
    )

    sample_queries = queries[
        queries["query_id"].isin(selected_query_ids)
    ].copy()

    sample_qrels = valid_qrels[
        valid_qrels["query_id"].isin(selected_query_ids)
    ].copy()

    # 4. 收集全部正确文档
    positive_ids = set(sample_qrels["corpus_id"])

    if len(positive_ids) > CORPUS_COUNT:
        raise ValueError(
            "正确文档数量超过目标 Corpus 数量"
        )

    # 5. 随机补充负例文档
    negative_ids = sorted(corpus_ids - positive_ids)

    needed = CORPUS_COUNT - len(positive_ids)
    negative_sample = rng.sample(negative_ids, needed)

    selected_corpus_ids = positive_ids | set(negative_sample)

    sample_corpus = corpus[
        corpus["corpus_id"].isin(selected_corpus_ids)
    ].copy()

    # 6. 检查样本完整性
    assert len(sample_queries) == QUERY_COUNT
    assert len(sample_corpus) == CORPUS_COUNT
    assert set(sample_qrels["corpus_id"]) <= set(
        sample_corpus["corpus_id"]
    )

    # 7. 保存数据
    sample_queries.to_json(
        OUTPUT_DIR / "queries.jsonl",
        orient="records",
        lines=True,
        force_ascii=False
    )

    sample_corpus.to_json(
        OUTPUT_DIR / "corpus.jsonl",
        orient="records",
        lines=True,
        force_ascii=False
    )

    sample_qrels.to_json(
        OUTPUT_DIR / "qrels.jsonl",
        orient="records",
        lines=True,
        force_ascii=False
    )

    info = {
        "dataset": "C-MTEB/DuRetrieval",
        "split": "dev",
        "seed": SEED,
        "query_count": len(sample_queries),
        "corpus_count": len(sample_corpus),
        "positive_document_count": len(positive_ids),
        "qrel_count": len(sample_qrels),
        "sampling": "all positives + random negatives",
    }

    (OUTPUT_DIR / "manifest.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print("===== DuRetrieval 抽样完成 =====")
    print(f"Queries: {len(sample_queries)}")
    print(f"Corpus: {len(sample_corpus)}")
    print(f"Qrels: {len(sample_qrels)}")
    print(f"正例文档数: {len(positive_ids)}")
    print(f"保存位置: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()