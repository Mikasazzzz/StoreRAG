
"""DuRetrieval 数据关系与评估输入的自动化测试。"""

import pytest


def validate_dataset(queries, corpus, qrels):
    """检查 Query、Corpus 和 Qrels 的 ID 关联。"""

    query_ids = set(queries)
    corpus_ids = set(corpus)

    if not query_ids:
        raise ValueError("Query 集合不能为空")

    if not corpus_ids:
        raise ValueError("Corpus 集合不能为空")

    if not qrels:
        raise ValueError("Qrels 不能为空")

    for query_id, relevant_ids in qrels.items():
        if query_id not in query_ids:
            raise ValueError(
                f"Qrels 引用了不存在的 Query：{query_id}"
            )

        if not relevant_ids:
            raise ValueError(
                f"Query {query_id} 没有相关文档"
            )

        for doc_id in relevant_ids:
            if doc_id not in corpus_ids:
                raise ValueError(
                    f"Qrels 正例不存在于 Corpus：{doc_id}"
                )


@pytest.fixture
def sample_dataset():
    """构造最小且合法的测试数据。"""

    queries = {
        "Q001": "Redis RDB 和 AOF 有什么区别？",
        "Q002": "FAISS 的作用是什么？",
    }

    corpus = {
        "D001": "RDB 使用快照进行持久化。",
        "D002": "AOF 记录 Redis 写操作命令。",
        "D003": "FAISS 用于向量相似度检索。",
    }

    qrels = {
        "Q001": {"D001", "D002"},
        "Q002": {"D003"},
    }

    return queries, corpus, qrels


def test_valid_dataset(sample_dataset):
    """合法数据应通过校验。"""

    validate_dataset(*sample_dataset)


def test_missing_query(sample_dataset):
    """Qrels 不能引用不存在的 Query。"""

    queries, corpus, qrels = sample_dataset

    invalid_qrels = {
        **qrels,
        "Q999": {"D001"},
    }

    with pytest.raises(ValueError, match="不存在的 Query"):
        validate_dataset(
            queries, corpus, invalid_qrels
        )


def test_missing_positive_document(sample_dataset):
    """Qrels 正例必须真实存在于 Corpus。"""

    queries, corpus, qrels = sample_dataset

    invalid_qrels = {
        **qrels,
        "Q001": {"D001", "D999"},
    }

    with pytest.raises(ValueError, match="不存在于 Corpus"):
        validate_dataset(
            queries, corpus, invalid_qrels
        )


def test_query_without_positive(sample_dataset):
    """每个被评估的 Query 都必须有正例。"""

    queries, corpus, qrels = sample_dataset

    invalid_qrels = {
        **qrels,
        "Q001": set(),
    }

    with pytest.raises(ValueError, match="没有相关文档"):
        validate_dataset(
            queries, corpus, invalid_qrels
        )


@pytest.mark.parametrize(
    "queries,corpus,qrels",
    [
        ({}, {"D001": "文档"}, {"Q001": {"D001"}}),
        ({"Q001": "问题"}, {}, {"Q001": {"D001"}}),
        ({"Q001": "问题"}, {"D001": "文档"}, {}),
    ],
)
def test_empty_dataset(queries, corpus, qrels):
    """关键数据集合不能为空。"""

    with pytest.raises(ValueError):
        validate_dataset(queries, corpus, qrels)