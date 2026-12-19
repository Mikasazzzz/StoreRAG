"""DuRetrieval 检索指标。"""

import math
from statistics import mean


def _deduplicate_preserving_order(values):
    seen = set()
    result = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result



def retrieval_metrics(
    retrieved_ids,
    relevant_ids,
    cutoffs=(1, 5, 10),
):
    """计算 Recall、Precision、HitRate、F1、MRR、NDCG。"""

    retrieved = _deduplicate_preserving_order([
        str(item) for item in retrieved_ids
    ])

    relevant = {
        str(item) for item in relevant_ids
    }

    if not relevant:
        raise ValueError("当前 Query 没有正例标注")

    if not cutoffs or any(k <= 0 for k in cutoffs):
        raise ValueError("cutoffs 必须为正整数")

    metrics = {}

    for k in cutoffs:
        top_ids = retrieved[:k]

        hits = len(relevant.intersection(top_ids))

        # 1. Recall：所有相关文档中召回了多少
        recall = hits / len(relevant)

        # 2. Precision：Top-K 中相关文档占比
        precision = hits / k

        # 3. HitRate：是否至少命中一个相关文档
        hit_rate = float(hits > 0)

        # 4. F1：Precision 和 Recall 的调和平均
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall > 0
            else 0.0
        )

        metrics[f"recall@{k}"] = recall
        metrics[f"precision@{k}"] = precision
        metrics[f"hit@{k}"] = hit_rate
        metrics[f"f1@{k}"] = f1

    # 5. MRR：第一个正确文档的倒数排名
    max_cutoff = max(cutoffs)

    reciprocal_rank = 0.0

    for rank, item in enumerate(
        retrieved[:max_cutoff],
        start=1,
    ):
        if item in relevant:
            reciprocal_rank = 1.0 / rank
            break

    metrics[f"mrr@{max_cutoff}"] = reciprocal_rank

    # 6. NDCG：相关文档的整体排序质量
    dcg = sum(
        1.0 / math.log2(rank + 1)
        for rank, item in enumerate(
            retrieved[:max_cutoff],
            start=1,
        )
        if item in relevant
    )

    ideal_hits = min(len(relevant), max_cutoff)

    idcg = sum(
        1.0 / math.log2(rank + 1)
        for rank in range(1, ideal_hits + 1)
    )

    metrics[f"ndcg@{max_cutoff}"] = (
        dcg / idcg if idcg else 0.0
    )

    return metrics


def average_metrics(
    metric_rows,
):
    """按指标名称计算平均值。"""

    if not metric_rows:
        return {}

    names = metric_rows[0].keys()
    return {
        name: mean(row[name] for row in metric_rows)
        for name in names
    }


def percentile(values, ratio):
    """使用最近秩方法计算百分位数。"""

    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(
        len(ordered) - 1,
        max(0, math.ceil(ratio * len(ordered)) - 1),
    )
    return ordered[index]


def extended_retrieval_metrics(
    retrieved_ids: list[str],
    relevant_ids: set[str],
    cutoffs: tuple[int, ...] = (1, 5, 10),
) -> dict[str, float]:
    """计算检索精确率、召回率、命中率和 F1。"""

    if not relevant_ids:
        raise ValueError("当前 Query 没有正例标注")

    metrics = {}

    for k in cutoffs:
        top_k_ids = retrieved_ids[:k]

        # Top-K 中命中的相关文档
        hits = len(
            set(top_k_ids) & relevant_ids
        )

        # 召回率
        recall = hits / len(relevant_ids)

        # 精确率
        precision = hits / k

        # 命中率：是否至少召回一个相关文档
        hit_rate = 1.0 if hits > 0 else 0.0

        # F1：Precision 和 Recall 的调和平均
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall > 0
            else 0.0
        )

        metrics[f"recall@{k}"] = recall
        metrics[f"precision@{k}"] = precision
        metrics[f"hit_rate@{k}"] = hit_rate
        metrics[f"f1@{k}"] = f1

    return metrics
