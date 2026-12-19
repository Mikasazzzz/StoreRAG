
"""DuRetrieval 加权 RRF 离线消融实验。"""

import json
import random
from pathlib import Path

from eval.metrics import retrieval_metrics, average_metrics


ROOT = Path(__file__).resolve().parents[1]

REPORT_PATH = (
    ROOT / "eval" / "results"
    / "duretrieval_200_comparison.json"
)

OUTPUT_PATH = (
    ROOT / "eval" / "results"
    / "weighted_rrf_experiment.json"
)

WEIGHTS = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
SEED = 42
TOP_K = 10


def weighted_rrf(dense_ids, bm25_ids, weight, rrf_k):
    """对两路已经召回的候选文档重新进行加权排序。"""

    scores = {}
    dense_ranks = {
        doc_id: rank
        for rank, doc_id in enumerate(dense_ids, start=1)
    }
    bm25_ranks = {
        doc_id: rank
        for rank, doc_id in enumerate(bm25_ids, start=1)
    }

    for rank, doc_id in enumerate(dense_ids, start=1):
        scores[doc_id] = (
            scores.get(doc_id, 0.0)
            + weight / (rrf_k + rank)
        )

    for rank, doc_id in enumerate(bm25_ids, start=1):
        scores[doc_id] = (
            scores.get(doc_id, 0.0)
            + (1 - weight) / (rrf_k + rank)
        )

    # 分数相等时使用固定规则，确保结果可复现
    ranked = sorted(
        scores,
        key=lambda doc_id: (
            -scores[doc_id],
            dense_ranks.get(doc_id, float("inf")),
            bm25_ranks.get(doc_id, float("inf")),
            doc_id,
        ),
    )

    return ranked[:TOP_K]


def evaluate(query_ids, cases, weight, rrf_k):
    """对指定 Query 集合计算宏平均指标。"""

    all_metrics = []

    for query_id in query_ids:
        dense = cases["dense"][query_id]
        bm25 = cases["bm25"][query_id]

        retrieved_ids = weighted_rrf(
            dense["retrieved_ids"],
            bm25["retrieved_ids"],
            weight,
            rrf_k,
        )

        metrics = retrieval_metrics(
            retrieved_ids,
            set(dense["relevant_ids"]),
            cutoffs=(1, 5, 10),
        )

        all_metrics.append(metrics)

    return average_metrics(all_metrics)


def main():
    report = json.loads(
        REPORT_PATH.read_text(encoding="utf-8")
    )

    # 读取每种策略的逐题检索结果
    cases = {}


    for strategy in ("dense", "bm25", "hybrid"):
        rows = report["cases"][strategy]

        cases[strategy] = {
            str(row["query_id"]): row
            for row in rows
        }

        if len(cases[strategy]) != len(rows):
            raise ValueError(
                f"{strategy} 存在重复 Query ID"
            )

    query_ids = sorted(cases["dense"])

    if not (
        set(query_ids)
        == set(cases["bm25"])
        == set(cases["hybrid"])
    ):
        raise ValueError("三种策略的 Query 不一致")

    if len(query_ids) < 2:
        raise ValueError("样本不足，无法划分数据集")

    config = report["configuration"]

    # 离线实验只能重排已有的候选集合
    if (
        config["dense_k"] != 10
        or config["bm25_k"] != 10
        or config["top_k"] != 10
    ):
        raise ValueError(
            "当前脚本要求原实验 dense_k=10、"
            "bm25_k=10、top_k=10"
        )

    rrf_k = config["rrf_k"]

    # 先验证等权 RRF 能否复现原 Hybrid
    mismatched = []

    for query_id in query_ids:
        replay = weighted_rrf(
            cases["dense"][query_id]["retrieved_ids"],
            cases["bm25"][query_id]["retrieved_ids"],
            0.5,
            rrf_k,
        )

        original = cases["hybrid"][
            query_id
        ]["retrieved_ids"][:TOP_K]

        if replay != original:
            mismatched.append(query_id)

    print(
        "等权 RRF 排名不一致的问题数:",
        len(mismatched),
    )

    if mismatched:
        print("前 5 个不一致的 Query:", mismatched[:5])
        raise RuntimeError(
            "离线 RRF 未能完全复现现有 Hybrid 排名。"
            "请先核对项目的 RRF 去重、排序和并列处理逻辑，"
            "不要把本脚本结果直接当成线上策略的改进。"
        )

    # 固定随机种子，划分调参集和保留测试集
    rng = random.Random(SEED)
    rng.shuffle(query_ids)

    split = len(query_ids) // 2
    train_ids = query_ids[:split]
    test_ids = query_ids[split:]

    print(f"调参集: {len(train_ids)} 道")
    print(f"测试集: {len(test_ids)} 道")

    experiments = []

    # 只使用调参集选择权重
    for weight in WEIGHTS:
        metrics = evaluate(
            train_ids, cases, weight, rrf_k
        )

        experiments.append({
            "dense_weight": weight,
            "bm25_weight": round(1 - weight, 2),
            "train_metrics": metrics,
        })

        print(
            f"Dense={weight:.1f}, "
            f"BM25={1-weight:.1f}, "
            f"Recall@10={metrics['recall@10']:.4f}, "
            f"NDCG@10={metrics['ndcg@10']:.4f}"
        )

    # 主要选择目标：Recall@10
    # 并列时优先 NDCG@10，再优先较简单的配置
    best = max(
        experiments,
        key=lambda row: (
            row["train_metrics"]["recall@10"],
            row["train_metrics"]["ndcg@10"],
            -row["dense_weight"],
        ),
    )

    best_weight = best["dense_weight"]

    print("\n===== 最优权重（调参集） =====")
    print(f"Dense: {best_weight:.1f}")
    print(f"BM25: {1 - best_weight:.1f}")

    # 在保留测试集比较原等权 RRF 和新权重
    baseline = evaluate(
        test_ids, cases, 0.5, rrf_k
    )
    optimized = evaluate(
        test_ids, cases, best_weight, rrf_k
    )

    print("\n===== 保留测试集 =====")

    for key in (
        "precision@10",
        "recall@10",
        "mrr@10",
        "ndcg@10",
    ):
        before = baseline[key]
        after = optimized[key]

        print(
            f"{key:<15}"
            f"Before={before:.4f}  "
            f"After={after:.4f}  "
            f"Delta={after-before:+.4f}"
        )

    result = {
        "dataset": "DuRetrieval custom sample",
        "seed": SEED,
        "rrf_k": rrf_k,
        "train_query_ids": train_ids,
        "test_query_ids": test_ids,
        "experiments": experiments,
        "best_dense_weight": best_weight,
        "test_baseline": baseline,
        "test_optimized": optimized,
    }

    OUTPUT_PATH.parent.mkdir(
        parents=True, exist_ok=True
    )

    OUTPUT_PATH.write_text(
        json.dumps(
            result, ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )

    print(f"\n报告已保存: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()