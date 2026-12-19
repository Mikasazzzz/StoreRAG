"""DuRetrieval 200 题 Dense / BM25 / Hybrid 检索基准。"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from app.services.bm25_service import BM25Service
from app.services.cache_service import CacheService
from app.services.embedding_service import EmbeddingService
from app.services.faiss_service import FAISSService
from app.services.hybrid_search_service import HybridSearchService
from app.services.reranker_service import RerankerService
from eval.metrics import average_metrics, percentile, retrieval_metrics


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = (
    ROOT / "data" / "benchmarks" / "duretrieval"
)
DEFAULT_OUTPUT = (
    ROOT / "eval" / "results" / "duretrieval_200_comparison.json"
)
DEFAULT_RERANK_OUTPUT = (
    ROOT / "eval" / "results" / "duretrieval_200_rerank_comparison.json"
)


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def document_corpus_id(result) -> str:
    corpus_id = result.document.metadata.get("corpus_id")
    if corpus_id is None:
        raise ValueError(
            "检索结果缺少 corpus_id metadata: "
            f"{result.document.metadata}"
        )
    return str(corpus_id)


def evaluate_strategy(
    *,
    service: HybridSearchService,
    group_name: str,
    strategy: str,
    queries: list[dict],
    relevant_by_query: dict[str, set[str]],
    dense_k: int,
    bm25_k: int,
    top_k: int,
    rrf_k: int,
    warmup: int,
    rerank: bool,
    checkpoint_path: Path | None = None,
    resume: bool = False,
    checkpoint_every: int = 10,
    checkpoint_config: dict | None = None,
) -> dict:
    """执行单个检索策略并返回逐题与汇总指标。"""

    rows = []
    if checkpoint_path is not None and checkpoint_path.exists():
        if resume:
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            if checkpoint.get("configuration") != checkpoint_config:
                raise ValueError(
                    f"断点配置与当前测评不一致，拒绝续跑：{checkpoint_path}"
                )
            rows = checkpoint.get("cases", [])
            expected_ids = [
                str(query["query_id"]) for query in queries[:len(rows)]
            ]
            actual_ids = [row["query_id"] for row in rows]
            if actual_ids != expected_ids:
                raise ValueError("断点中的 Query 顺序与当前数据不一致")
            print(f"[{group_name}] 恢复进度：{len(rows)}/{len(queries)}")
        else:
            checkpoint_path.unlink()

    if len(rows) < len(queries):
        for query in queries[:warmup]:
            service.search(
                query=query["query"],
                strategy=strategy,
                dense_k=dense_k,
                bm25_k=bm25_k,
                top_k=top_k,
                rrf_k=rrf_k,
                rerank=rerank,
            )

    latencies = [float(row["latency_ms"]) for row in rows]
    cutoffs = tuple(
        cutoff for cutoff in (1, 3, 5, 10)
        if cutoff <= top_k
    )

    for index, query in enumerate(
        queries[len(rows):], start=len(rows) + 1
    ):
        started_at = time.perf_counter()
        response = service.search(
            query=query["query"],
            strategy=strategy,
            dense_k=dense_k,
            bm25_k=bm25_k,
            top_k=top_k,
            rrf_k=rrf_k,
            rerank=rerank,
        )
        latency_ms = (
            time.perf_counter() - started_at
        ) * 1000
        latencies.append(latency_ms)

        query_id = str(query["query_id"])
        relevant_ids = relevant_by_query[query_id]
        retrieved_ids = [
            document_corpus_id(result)
            for result in response.results
        ]
        metrics = retrieval_metrics(
            retrieved_ids,
            relevant_ids,
            cutoffs=cutoffs,
        )
        # 原 metrics.py 只计算最大 K 的 MRR、NDCG；
        # 额外计算一次 K=3，不改变现有指标实现。
        if 3 in cutoffs and max(cutoffs) > 3:
            top3_metrics = retrieval_metrics(
                retrieved_ids, relevant_ids, cutoffs=(3,)
            )
            metrics["mrr@3"] = top3_metrics["mrr@3"]
            metrics["ndcg@3"] = top3_metrics["ndcg@3"]

        rows.append({
            "query_id": query_id,
            "query": query["query"],
            "relevant_ids": sorted(relevant_ids),
            "retrieved_ids": retrieved_ids,
            "result_details": [
                {
                    "corpus_id": document_corpus_id(result),
                    "dense_rank": result.dense_rank,
                    "bm25_rank": result.bm25_rank,
                    "rrf_score": result.rrf_score,
                    "rerank_score": result.rerank_score,
                }
                for result in response.results
            ],
            "latency_ms": round(latency_ms, 3),
            "metrics": metrics,
        })

        if (
            checkpoint_path is not None
            and (index % checkpoint_every == 0 or index == len(queries))
        ):
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = checkpoint_path.with_name(
                checkpoint_path.name + ".tmp"
            )
            temporary_path.write_text(
                json.dumps(
                    {"configuration": checkpoint_config, "cases": rows},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            temporary_path.replace(checkpoint_path)

        if index % 10 == 0 or index == len(queries):
            print(f"[{group_name}] {index}/{len(queries)}", flush=True)

    averages = average_metrics([
        row["metrics"]
        for row in rows
    ])
    summary = {
        "group": group_name,
        "strategy": strategy,
        "rerank": rerank,
        "query_count": len(rows),
        "top_k": top_k,
        "average_metrics": averages,
        "latency_ms": {
            "mean": sum(latencies) / len(latencies),
            "p50": percentile(latencies, 0.50),
            "p95": percentile(latencies, 0.95),
        },
    }
    return {
        "summary": summary,
        "cases": rows,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="DuRetrieval 三种检索策略基准"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
    )
    parser.add_argument(
        "--index-dir",
        type=Path,
        default=DEFAULT_DATA_DIR / "faiss_index",
    )
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--dense-k", type=int, default=10)
    parser.add_argument("--bm25-k", type=int, default=10)
    parser.add_argument("--rrf-k", type=int, default=60)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--only-groups",
        type=str,
        default=None,
        help="只运行指定组，逗号分隔，如 dense,dense_rerank",
    )
    parser.add_argument(
        "--checkpoint-every",
        type=int,
        default=10,
        help="每多少题保存一次进度（默认 10）",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="从当前 --output 对应的分组断点文件续跑",
    )
    parser.add_argument(
        "--include-rerank",
        action="store_true",
        help="增加 Dense + CrossEncoder 对比组",
    )
    parser.add_argument(
        "--include-hybrid-rerank",
        action="store_true",
        help="增加 Hybrid + CrossEncoder 对比组",
    )
    parser.add_argument(
        "--rerank-model",
        type=Path,
        default=ROOT / "models" / "bge-reranker-base",
    )
    parser.add_argument(
        "--rerank-candidate-k",
        type=int,
        default=20,
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
    )
    return parser.parse_args()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(
            encoding="utf-8",
            errors="replace",
        )

    args = parse_args()
    if args.checkpoint_every < 1:
        raise ValueError("--checkpoint-every 必须大于 0")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit 必须大于 0")
    if args.rerank_candidate_k < args.top_k and (
        args.include_rerank or args.include_hybrid_rerank
    ):
        raise ValueError("--rerank-candidate-k 不能小于 --top-k")
    sample_dir = args.data_dir / "sample"
    queries = load_jsonl(sample_dir / "queries.jsonl")
    qrels = load_jsonl(sample_dir / "qrels.jsonl")

    if args.limit is not None:
        queries = queries[:args.limit]

    query_ids = {
        str(item["query_id"])
        for item in queries
    }
    relevant_by_query = {
        query_id: set()
        for query_id in query_ids
    }

    for item in qrels:
        query_id = str(item["query_id"])
        if query_id in query_ids and item["score"] > 0:
            relevant_by_query[query_id].add(
                str(item["corpus_id"])
            )

    missing = [
        query_id
        for query_id, relevant_ids in relevant_by_query.items()
        if not relevant_ids
    ]
    if missing:
        raise ValueError(
            f"{len(missing)} 个 Query 没有正例标注"
        )

    embedding_service = EmbeddingService()
    faiss_service = FAISSService(
        index_dir=args.index_dir,
        embedding_service=embedding_service,
    )
    snapshot = faiss_service.get_index_snapshot()

    if snapshot.version is None:
        raise FileNotFoundError(
            f"DuRetrieval FAISS 索引不存在：{args.index_dir}"
        )
    if len(snapshot.documents) != 10000 and args.limit is None:
        raise ValueError(
            "基准索引文档数量不是 10000："
            f"{len(snapshot.documents)}"
        )

    enable_reranker = (
        args.include_rerank
        or args.include_hybrid_rerank
    )
    reranker_service = RerankerService(
        enabled=enable_reranker,
        model_path=(
            str(args.rerank_model)
            if enable_reranker
            else None
        ),
    )

    hybrid_service = HybridSearchService(
        faiss_service=faiss_service,
        bm25_service=BM25Service(),
        reranker_service=reranker_service,
        cache_service=CacheService(redis_url=None),
        dense_k=args.dense_k,
        bm25_k=args.bm25_k,
        top_k=args.top_k,
        rrf_k=args.rrf_k,
    )

    groups = [
        {
            "name": "dense",
            "strategy": "dense",
            "rerank": False,
            "dense_k": args.dense_k,
            "bm25_k": args.bm25_k,
        },
        {
            "name": "bm25",
            "strategy": "bm25",
            "rerank": False,
            "dense_k": args.dense_k,
            "bm25_k": args.bm25_k,
        },
        {
            "name": "hybrid",
            "strategy": "hybrid",
            "rerank": False,
            "dense_k": args.dense_k,
            "bm25_k": args.bm25_k,
        },
    ]
    if args.include_rerank:
        groups.append({
            "name": "dense_rerank",
            "strategy": "dense",
            "rerank": True,
            "dense_k": args.rerank_candidate_k,
            "bm25_k": args.bm25_k,
        })
    if args.include_hybrid_rerank:
        groups.append({
            "name": "hybrid_rerank",
            "strategy": "hybrid",
            "rerank": True,
            "dense_k": args.rerank_candidate_k,
            "bm25_k": args.rerank_candidate_k,
        })

    if args.only_groups:
        selected = [
            name.strip()
            for name in args.only_groups.split(",")
            if name.strip()
        ]
        available = {group["name"] for group in groups}
        unknown = set(selected) - available
        if unknown:
            raise ValueError(
                f"未知或未启用的实验组：{sorted(unknown)}；"
                f"可用：{sorted(available)}"
            )
        groups = [group for group in groups if group["name"] in selected]
        if not groups:
            raise ValueError("--only-groups 不能是空值")

    output_path = args.output or (
        DEFAULT_RERANK_OUTPUT if enable_reranker else DEFAULT_OUTPUT
    )
    strategy_results = {}
    for group in groups:
        name = group["name"]
        print(f"\n===== Running {name} =====")
        strategy_results[name] = evaluate_strategy(
            service=hybrid_service,
            group_name=name,
            strategy=group["strategy"],
            queries=queries,
            relevant_by_query=relevant_by_query,
            dense_k=group["dense_k"],
            bm25_k=group["bm25_k"],
            top_k=args.top_k,
            rrf_k=args.rrf_k,
            warmup=min(args.warmup, len(queries)),
            rerank=group["rerank"],
            checkpoint_path=output_path.with_name(
                f"{output_path.stem}.{name}.checkpoint.json"
            ),
            resume=args.resume,
            checkpoint_every=args.checkpoint_every,
            checkpoint_config={
                "group": name,
                "strategy": group["strategy"],
                "rerank": group["rerank"],
                "dense_k": group["dense_k"],
                "bm25_k": group["bm25_k"],
                "top_k": args.top_k,
                "rrf_k": args.rrf_k,
                "index_version": snapshot.version,
                "rerank_model": (
                    str(args.rerank_model) if group["rerank"] else None
                ),
                "query_ids": [str(query["query_id"]) for query in queries],
            },
        )

    report = {
        "created_at": datetime.now().astimezone().isoformat(),
        "dataset": "C-MTEB/DuRetrieval dev sample",
        "query_count": len(queries),
        "index_version": snapshot.version,
        "index_document_count": len(snapshot.documents),
        "configuration": {
            "groups": [
                group["name"]
                for group in groups
            ],
            "dense_k": args.dense_k,
            "bm25_k": args.bm25_k,
            "rrf_k": args.rrf_k,
            "top_k": args.top_k,
            "rerank": enable_reranker,
            "rerank_model": (
                str(args.rerank_model)
                if enable_reranker
                else None
            ),
            "rerank_candidate_k": args.rerank_candidate_k,
            "redis_cache": False,
        },
        "results": {
            name: value["summary"]
            for name, value in strategy_results.items()
        },
        "cases": {
            name: value["cases"]
            for name, value in strategy_results.items()
        },
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


    print("\n===== DuRetrieval Summary =====")
    
    print(
        f'{"strategy":<16}'
        f'{"R@3":>9}'
        f'{"P@5":>9}'
        f'{"P@10":>9}'
        f'{"R@5":>9}'
        f'{"R@10":>9}'
        f'{"Hit@10":>9}'
        f'{"F1@10":>9}'
        f'{"MRR@10":>10}'
        f'{"NDCG@3":>10}'
        f'{"NDCG@10":>11}'
        f'{"P50(ms)":>11}'
        f'{"P95(ms)":>11}'
    )
    
    for group in groups:
        name = group["name"]
        summary = report["results"][name]
        metrics = summary["average_metrics"]
    
        print(
            f"{name:<16}"
            f"{metrics.get('recall@3', 0):>9.4f}"
            f"{metrics.get('precision@5', 0):>9.4f}"
            f"{metrics.get('precision@10', 0):>9.4f}"
            f"{metrics.get('recall@5', 0):>9.4f}"
            f"{metrics.get('recall@10', 0):>9.4f}"
            f"{metrics.get('hit@10', 0):>9.4f}"
            f"{metrics.get('f1@10', 0):>9.4f}"
            f"{metrics.get('mrr@10', 0):>10.4f}"
            f"{metrics.get('ndcg@3', 0):>10.4f}"
            f"{metrics.get('ndcg@10', 0):>11.4f}"
            f"{summary['latency_ms']['p50']:>11.2f}"
            f"{summary['latency_ms']['p95']:>11.2f}"
        )
    
    print(f"\nReport: {output_path}")


if __name__ == "__main__":
    main()
