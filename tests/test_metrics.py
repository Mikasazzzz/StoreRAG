
"""KnowFlow 检索评估指标的单元测试。"""

import pytest

from eval.metrics import retrieval_metrics, average_metrics


def test_recall_at_5():
    """检查 Recall@5 是否正确。"""

    result = retrieval_metrics(
        retrieved_ids=["D7", "D1", "D9", "D3", "D8"],
        relevant_ids={"D1", "D2", "D3", "D4"},
        cutoffs=(5,),
    )

    assert result["recall@5"] == pytest.approx(0.5)


def test_precision_at_5():
    """检查 Precision@5 是否正确。"""

    result = retrieval_metrics(
        retrieved_ids=["D7", "D1", "D9", "D3", "D8"],
        relevant_ids={"D1", "D2", "D3", "D4"},
        cutoffs=(5,),
    )

    assert result["precision@5"] == pytest.approx(0.4)


def test_hit_at_5():
    """只要 Top-5 中命中一个正例，Hit 就为 1。"""

    result = retrieval_metrics(
        retrieved_ids=["D7", "D1", "D9", "D8", "D6"],
        relevant_ids={"D1", "D2"},
        cutoffs=(5,),
    )

    assert result["hit@5"] == 1.0


def test_no_hit():
    """完全没有命中时，各项相关性指标应为 0。"""

    result = retrieval_metrics(
        retrieved_ids=["D7", "D8", "D9"],
        relevant_ids={"D1", "D2"},
        cutoffs=(5,),
    )

    assert result["recall@5"] == 0.0
    assert result["precision@5"] == 0.0
    assert result["hit@5"] == 0.0
    assert result["f1@5"] == 0.0
    assert result["mrr@5"] == 0.0
    assert result["ndcg@5"] == 0.0


def test_f1_at_5():
    """检查 F1 是否等于 Precision 和 Recall 的调和平均。"""

    result = retrieval_metrics(
        retrieved_ids=["D7", "D1", "D9", "D3", "D8"],
        relevant_ids={"D1", "D2", "D3", "D4"},
        cutoffs=(5,),
    )

    expected = 2 * 0.4 * 0.5 / (0.4 + 0.5)

    assert result["f1@5"] == pytest.approx(expected)


def test_mrr_first_hit_at_second():
    """第一个正例排第二，倒数排名为 1/2。"""

    result = retrieval_metrics(
        retrieved_ids=["D7", "D1", "D3"],
        relevant_ids={"D1", "D3"},
        cutoffs=(5,),
    )

    assert result["mrr@5"] == pytest.approx(0.5)


def test_ndcg_perfect_ranking():
    """所有正例排在最前面时，NDCG 应为 1。"""

    result = retrieval_metrics(
        retrieved_ids=["D1", "D2", "D7", "D8", "D9"],
        relevant_ids={"D1", "D2"},
        cutoffs=(5,),
    )

    assert result["ndcg@5"] == pytest.approx(1.0)


def test_ndcg_worse_ranking():
    """相关文档越靠后，NDCG 应降低。"""

    relevant = {"D1", "D2"}

    good = retrieval_metrics(
        ["D1", "D2", "D7", "D8", "D9"],
        relevant,
        cutoffs=(5,),
    )

    bad = retrieval_metrics(
        ["D7", "D8", "D1", "D9", "D2"],
        relevant,
        cutoffs=(5,),
    )

    assert good["ndcg@5"] > bad["ndcg@5"]


def test_multiple_cutoffs():
    """同一次调用应正确计算多个 K。"""

    result = retrieval_metrics(
        ["D1", "D7", "D2", "D8", "D9"],
        {"D1", "D2"},
        cutoffs=(1, 5, 10),
    )

    assert result["recall@1"] == pytest.approx(0.5)
    assert result["recall@5"] == pytest.approx(1.0)
    assert result["recall@10"] == pytest.approx(1.0)

    assert result["precision@1"] == pytest.approx(1.0)
    assert result["precision@5"] == pytest.approx(0.4)
    assert result["precision@10"] == pytest.approx(0.2)


def test_average_metrics():
    """检查多道题的指标是否正确取宏平均。"""

    values = [
        {"recall@5": 1.0, "precision@5": 0.4},
        {"recall@5": 0.5, "precision@5": 0.2},
    ]

    result = average_metrics(values)

    assert result["recall@5"] == pytest.approx(0.75)
    assert result["precision@5"] == pytest.approx(0.3)


def test_empty_relevant_ids():
    """没有正例标注的问题不能混进正常 Recall 评估。"""

    with pytest.raises(ValueError):
        retrieval_metrics(
            retrieved_ids=["D1", "D2"],
            relevant_ids=set(),
            cutoffs=(5,),
        )