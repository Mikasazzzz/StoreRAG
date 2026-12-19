
"""DuRetrieval 三路检索的错误案例分析。"""

import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

REPORT_PATH = (
    ROOT / "eval" / "results"
    / "duretrieval_200_comparison.json"
)

OUTPUT_PATH = (
    ROOT / "eval" / "results"
    / "duretrieval_error_analysis.json"
)

STRATEGIES = ("dense", "bm25", "hybrid")
CUTOFFS = (5, 10)


def load_cases(report):
    """将每种策略的结果转换为 Query ID -> 结果。"""

    result = {}

    for strategy in STRATEGIES:
        rows = report["cases"][strategy]

        indexed = {
            str(row["query_id"]): row
            for row in rows
        }

        if len(indexed) != len(rows):
            raise ValueError(
                f"{strategy} 存在重复 Query ID"
            )

        result[strategy] = indexed

    query_ids = set(result["dense"])

    for strategy in STRATEGIES[1:]:
        if set(result[strategy]) != query_ids:
            raise ValueError(
                f"{strategy} 的测试问题与 Dense 不一致"
            )

    return result


def analyze_at_k(cases, k):
    """分析固定 Top-K 下的融合增益和损失。"""

    counter = Counter()
    details = []

    for query_id, dense_case in cases["dense"].items():

        relevant = set(dense_case["relevant_ids"])

        if not relevant:
            raise ValueError(
                f"{query_id} 没有正例标注"
            )

        hits = {}

        for strategy in STRATEGIES:
            case = cases[strategy][query_id]

            if set(case["relevant_ids"]) != relevant:
                raise ValueError(
                    f"{query_id} 的 Qrels 不一致"
                )

            retrieved = case["retrieved_ids"][:k]

            if len(retrieved) != len(set(retrieved)):
                raise ValueError(
                    f"{strategy} 检索结果存在重复文档"
                )

            hits[strategy] = set(retrieved) & relevant

        dense_hits = hits["dense"]
        bm25_hits = hits["bm25"]
        hybrid_hits = hits["hybrid"]

        dense_count = len(dense_hits)
        bm25_count = len(bm25_hits)
        hybrid_count = len(hybrid_hits)

        # 判断 Hybrid 相比 Dense 的净变化
        if hybrid_count > dense_count:
            category = "hybrid_better"
        elif hybrid_count < dense_count:
            category = "hybrid_worse"
        else:
            category = "equal"

        counter[category] += 1

        # BM25 在 Dense 之外找到的新正例
        bm25_extra = bm25_hits - dense_hits

        if bm25_extra:
            counter["bm25_complement"] += 1

        # Dense 完全失败，而 BM25 成功
        if not dense_hits and bm25_hits:
            counter["dense_miss_bm25_hit"] += 1

        # Hybrid 相对于 Dense 丢失的正例
        lost = dense_hits - hybrid_hits

        # Hybrid 相对于 Dense 新增的正例
        gained = hybrid_hits - dense_hits

        if lost:
            counter["hybrid_lost_positive"] += 1

        if gained:
            counter["hybrid_gained_positive"] += 1

        if dense_hits and not hybrid_hits:
            counter["dense_hit_hybrid_miss"] += 1

        if hybrid_hits and not dense_hits:
            counter["hybrid_hit_dense_miss"] += 1

        if not dense_hits and not bm25_hits:
            counter["both_single_retrievers_miss"] += 1

        details.append({
            "query_id": query_id,
            "query": dense_case["query"],
            "category": category,
            "relevant_count": len(relevant),
            "dense_hits": dense_count,
            "bm25_hits": bm25_count,
            "hybrid_hits": hybrid_count,
            "dense_recall": dense_count / len(relevant),
            "hybrid_recall": hybrid_count / len(relevant),
            "recall_delta": (
                hybrid_count - dense_count
            ) / len(relevant),
            "bm25_extra_ids": sorted(bm25_extra),
            "hybrid_lost_ids": sorted(lost),
            "hybrid_gained_ids": sorted(gained),
            "dense_top_k": cases["dense"][
                query_id
            ]["retrieved_ids"][:k],
            "bm25_top_k": cases["bm25"][
                query_id
            ]["retrieved_ids"][:k],
            "hybrid_top_k": cases["hybrid"][
                query_id
            ]["retrieved_ids"][:k],
        })

    return {
        "top_k": k,
        "query_count": len(details),
        "statistics": dict(counter),
        "cases": details,
    }


def main():
    report = json.loads(
        REPORT_PATH.read_text(encoding="utf-8")
    )

    cases = load_cases(report)

    results = {}

    for k in CUTOFFS:
        analysis = analyze_at_k(cases, k)
        results[f"top_{k}"] = analysis

        stats = analysis["statistics"]

        print(f"\n===== Error Analysis Top-{k} =====")

        print(
            "Hybrid 更好:",
            stats.get("hybrid_better", 0)
        )
        print(
            "Hybrid 更差:",
            stats.get("hybrid_worse", 0)
        )
        print(
            "召回数量相同:",
            stats.get("equal", 0)
        )
        print(
            "BM25 提供互补正例:",
            stats.get("bm25_complement", 0)
        )
        print(
            "Hybrid 丢失 Dense 正例:",
            stats.get("hybrid_lost_positive", 0)
        )
        print(
            "Hybrid 新增正例:",
            stats.get("hybrid_gained_positive", 0)
        )

        # 打印退化最严重的 5 道题
        worst_cases = sorted(
            (
                case for case in analysis["cases"]
                if case["recall_delta"] < 0
            ),
            key=lambda x: x["recall_delta"],
        )[:5]

        print("\n退化最严重的 5 道题:")

        for case in worst_cases:
            print(
                f"问题: {case['query']}\n"
                f"Dense: {case['dense_hits']}  "
                f"Hybrid: {case['hybrid_hits']}  "
                f"Recall 差值: {case['recall_delta']:.3f}\n"
            )

    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    OUTPUT_PATH.write_text(
        json.dumps(
            results,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"\n分析结果已保存: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()