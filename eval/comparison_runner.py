"""Basic RAG 与 Agentic RAG 批量对比运行器。

运行器通过 HTTP 调用两个真实接口，对同一批问题分别收集答案、来源、
关键词覆盖率、重试次数和耗时，最后生成逐题结果与聚合报告。

Basic RAG 调用 /api/v1/basic-rag，Agentic RAG 调用 /api/v1/chat。
为避免固定调用顺序造成缓存预热偏差，运行器会按题目交替两个系统的执行顺序。
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import httpx

from eval.e2e_cases import EVAL_CASES


def keyword_coverage(answer: str, expected_keywords: list[str]) -> float | None:
    """仅统计参考关键词出现比例，不等于事实正确率。"""
    if not expected_keywords:
        return None
    text = answer.casefold()
    return sum(word.casefold() in text for word in expected_keywords) / len(expected_keywords)



DEFAULT_BASE_URL = "http://127.0.0.1:8000"
RAG_ENDPOINTS = {
    "basic": "/api/v1/basic-rag",
    "agentic": "/api/v1/chat",
}


def _average(values: list[float | int | None]) -> float | None:
    """忽略 None 后计算平均值；没有有效样本时返回 None。"""

    available = [value for value in values if value is not None]
    if not available:
        return None
    return sum(available) / len(available)


def _rate(values: list[bool | None]) -> float | None:
    """计算布尔结果中 True 的比例，并忽略未执行检查的 None。"""

    available = [value for value in values if value is not None]
    if not available:
        return None
    return sum(available) / len(available)


def call_rag(
    client: httpx.Client,
    base_url: str,
    endpoint: str,
    question: str,
    request_options: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], float]:
    """调用一个 RAG 接口并返回 JSON 响应及客户端观测耗时。

    request_duration_ms 从发出 HTTP 请求开始计时，包含网络传输和服务执行，
    可用于和接口 metadata 中的服务内部 duration_ms 交叉比较。
    """

    started_at = time.perf_counter()
    response = client.post(
        f"{base_url.rstrip('/')}{endpoint}",
        json={"question": question, **(request_options or {})},
    )
    request_duration_ms = (
        time.perf_counter() - started_at
    ) * 1000
    response.raise_for_status()
    return response.json(), request_duration_ms


def evaluate_case(
    case: dict[str, Any],
    rag_type: str,
    response: dict[str, Any],
    request_duration_ms: float,
) -> dict[str, Any]:
    """把单个接口响应转换成统一的逐题指标。

    可回答问题会使用答案与 expected_keywords 计算关键词覆盖率；
    不可回答问题没有参考答案关键词，因此覆盖率保持 None。
    """

    answer = response["answer"]
    sources = response.get("sources") or []
    metadata = response.get("metadata") or {}

    coverage = None
    if case["answerable"]:
        coverage = keyword_coverage(
            answer,
            case.get("expected_keywords", []),
        )

    return {
        "rag_type": rag_type,
        "answer": answer,
        "source_count": len(sources),
        "sources": sources,
        "keyword_coverage": coverage,
        "is_relevant": metadata.get("is_relevant"),
        "is_grounded": metadata.get("is_grounded"),
        "retrieval_retries": metadata.get(
            "retrieval_retries",
            0,
        ),
        "generation_retries": metadata.get(
            "generation_retries",
            0,
        ),
        "server_duration_ms": metadata.get("duration_ms"),
        "request_duration_ms": round(
            request_duration_ms,
            2,
        ),
        "error": None,
    }


def evaluate_failure(
    rag_type: str,
    error: Exception,
    request_duration_ms: float,
) -> dict[str, Any]:
    """构造请求失败时的结果对象。

    单个系统失败不会中断整批实验。失败样本保留错误信息和耗时，
    其余业务指标填 None，并在最终汇总中计入 error_count。
    """

    return {
        "rag_type": rag_type,
        "answer": "",
        "source_count": 0,
        "sources": [],
        "keyword_coverage": None,
        "is_relevant": None,
        "is_grounded": None,
        "retrieval_retries": None,
        "generation_retries": None,
        "server_duration_ms": None,
        "request_duration_ms": round(
            request_duration_ms,
            2,
        ),
        "error": str(error),
    }


def compare_case(
    client: httpx.Client,
    base_url: str,
    case: dict[str, Any],
    execution_order: tuple[str, str] = (
        "basic",
        "agentic",
    ),
    request_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """对一个测试问题执行 Basic RAG 和 Agentic RAG。

    两个系统分别捕获异常，确保其中一个接口失败时另一个结果仍会保留。
    execution_order 会写入报告，便于复核实验调用顺序。
    """

    results = {}
    question = case["question"]

    for rag_type in execution_order:
        endpoint = RAG_ENDPOINTS[rag_type]
        started_at = time.perf_counter()

        try:
            response, request_duration_ms = call_rag(
                client=client,
                base_url=base_url,
                endpoint=endpoint,
                question=question,
                request_options=request_options,
            )
            results[rag_type] = evaluate_case(
                case=case,
                rag_type=rag_type,
                response=response,
                request_duration_ms=request_duration_ms,
            )

        except Exception as exc:
            request_duration_ms = (
                time.perf_counter() - started_at
            ) * 1000
            results[rag_type] = evaluate_failure(
                rag_type=rag_type,
                error=exc,
                request_duration_ms=request_duration_ms,
            )

    return {
        "question": question,
        "expected_answer": case["expected_answer"],
        "expected_keywords": case.get(
            "expected_keywords",
            [],
        ),
        "answerable": case["answerable"],
        "execution_order": list(execution_order),
        "results": results,
    }


def summarize_system(
    case_results: list[dict[str, Any]],
    rag_type: str,
) -> dict[str, Any]:
    """汇总某一种 RAG 策略在所有成功样本上的指标。

    平均值只使用成功请求，避免失败时将耗时和覆盖率错误地拉低；
    成功率与失败数则单独统计。相关性、证据通过率只对真实产生该结果的
    系统计算，因此 Basic RAG 的这些指标会显示为空。
    """

    results = [
        result["results"][rag_type]
        for result in case_results
    ]
    successful = [
        result for result in results
        if result["error"] is None
    ]

    return {
        "case_count": len(results),
        "success_count": len(successful),
        "error_count": len(results) - len(successful),
        "avg_keyword_coverage": _average([
            result["keyword_coverage"]
            for result in successful
        ]),
        "avg_source_count": _average([
            result["source_count"]
            for result in successful
        ]),
        "avg_server_duration_ms": _average([
            result["server_duration_ms"]
            for result in successful
        ]),
        "avg_request_duration_ms": _average([
            result["request_duration_ms"]
            for result in successful
        ]),
        "avg_retrieval_retries": _average([
            result["retrieval_retries"]
            for result in successful
        ]),
        "avg_generation_retries": _average([
            result["generation_retries"]
            for result in successful
        ]),
        "relevance_rate": _rate([
            result["is_relevant"]
            for result in successful
        ]),
        "grounded_rate": _rate([
            result["is_grounded"]
            for result in successful
        ]),
    }


def build_report(
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    """根据逐题结果生成两种系统的汇总和差值报告。

    差值统一定义为 Agentic - Basic：正值表示 Agentic 更高，
    对耗时而言就是 Agentic 使用了更多时间。
    """

    summaries = {
        rag_type: summarize_system(cases, rag_type)
        for rag_type in RAG_ENDPOINTS
    }

    def delta(metric: str) -> float | None:
        """计算同一指标上 Agentic 相对 Basic 的增量。"""

        basic = summaries["basic"][metric]
        agentic = summaries["agentic"][metric]
        if basic is None or agentic is None:
            return None
        return agentic - basic

    return {
        "endpoints": RAG_ENDPOINTS,
        "summaries": summaries,
        "agentic_minus_basic": {
            "keyword_coverage": delta(
                "avg_keyword_coverage"
            ),
            "source_count": delta("avg_source_count"),
            "server_duration_ms": delta(
                "avg_server_duration_ms"
            ),
            "retrieval_retries": delta(
                "avg_retrieval_retries"
            ),
            "generation_retries": delta(
                "avg_generation_retries"
            ),
        },
        "cases": cases,
    }


def run_comparison(
    client: httpx.Client,
    base_url: str,
    cases: list[dict[str, Any]],
    delay_seconds: float = 0.0,
    request_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按测试集逐题运行两个 RAG 系统并返回完整报告。

    偶数题先执行 Basic，奇数题先执行 Agentic，以均衡模型、FAISS 和
    HTTP 连接缓存的预热影响。delay_seconds 用于控制请求速率。
    """

    results = []

    for index, case in enumerate(cases):
        print(
            f"[{index + 1}/{len(cases)}] {case['question']}"
        )
        execution_order = (
            ("basic", "agentic")
            if index % 2 == 0
            else ("agentic", "basic")
        )
        results.append(
            compare_case(
                client=client,
                base_url=base_url,
                case=case,
                execution_order=execution_order,
                request_options=request_options,
            )
        )

        if delay_seconds > 0 and index < len(cases) - 1:
            time.sleep(delay_seconds)

    return build_report(results)


def _format_percentage(value: float | None) -> str:
    """把 0 到 1 的比例格式化成百分比文本。"""

    if value is None:
        return "-"
    return f"{value * 100:.1f}%"


def _format_number(
    value: float | None,
    digits: int = 1,
) -> str:
    """按指定小数位格式化数值；缺失值显示为短横线。"""

    if value is None:
        return "-"
    return f"{value:.{digits}f}"


def print_summary(report: dict[str, Any]) -> None:
    """把聚合指标打印成终端对比表，并输出 Agentic 相对 Basic 的差值。"""

    print("\n========== Basic RAG vs Agentic RAG ==========")
    print(
        "系统      成功  失败  关键词覆盖  来源数  "
        "服务耗时(ms)  检索重试  生成重试  证据通过率"
    )

    for rag_type in RAG_ENDPOINTS:
        summary = report["summaries"][rag_type]
        print(
            f"{rag_type:<8}"
            f"{summary['success_count']:>4}"
            f"{summary['error_count']:>6}"
            f"{_format_percentage(summary['avg_keyword_coverage']):>12}"
            f"{_format_number(summary['avg_source_count']):>8}"
            f"{_format_number(summary['avg_server_duration_ms']):>14}"
            f"{_format_number(summary['avg_retrieval_retries']):>10}"
            f"{_format_number(summary['avg_generation_retries']):>10}"
            f"{_format_percentage(summary['grounded_rate']):>12}"
        )

    print("\nAgentic - Basic 差值：")
    for metric, value in report[
        "agentic_minus_basic"
    ].items():
        print(f"  {metric}: {_format_number(value, 2)}")


def parse_args() -> argparse.Namespace:
    """解析服务地址、题目数量、超时、请求间隔和报告输出路径。"""

    parser = argparse.ArgumentParser(
        description="对比 Basic RAG 与 Agentic RAG"
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="只运行数据集中的前 N 个问题",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=0.0,
        help="每道题之间的等待时间",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="将完整对比报告写入 JSON 文件",
    )
    parser.add_argument(
        "--strategy", choices=["dense", "bm25", "hybrid"], default="dense"
    )
    parser.add_argument("--dense-k", type=int, default=10)
    parser.add_argument("--bm25-k", type=int, default=10)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--rerank", action="store_true",
                        help="默认不使用 CPU CrossEncoder，需要时显式开启")
    parser.add_argument("--no-multi-query", action="store_true",
                        help="关闭 Agentic 的 Multi-Query 补救")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> None:
    """运行器命令行入口：加载数据集、执行对比并可选保存 JSON。"""

    args = parse_args()
    cases = EVAL_CASES

    if args.limit is not None:
        if args.limit < 1:
            raise ValueError("--limit 必须大于 0")
        cases = cases[:args.limit]

    if not cases:
        raise ValueError("没有可用的测试问题")
    request_options = {
        "strategy": args.strategy,
        "dense_k": args.dense_k,
        "bm25_k": args.bm25_k,
        "top_k": args.top_k,
        "rerank": args.rerank,
        "use_multi_query": not args.no_multi_query,
    }
    if min(args.dense_k, args.bm25_k, args.top_k) < 1:
        raise ValueError("K 值必须大于 0")
    if args.dry_run:
        print(f"数据集：{len(cases)} 题，预计调用 {2 * len(cases)} 次")
        print(f"地址：{args.base_url}")
        print(f"请求配置：{request_options}")
        for case in cases[:2]:
            print(f"  {case['question']}")
        return
    if args.output is not None and args.output.exists():
        raise FileExistsError(f"已存在输出文件：{args.output}，请换文件名以避免覆盖")
    with httpx.Client(timeout=args.timeout) as client:
        report = run_comparison(
            client=client,
            base_url=args.base_url,
            cases=cases,
            delay_seconds=args.delay_seconds,
            request_options=request_options,
        )
    report["request_options"] = request_options

    print_summary(report)

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\n完整报告已写入：{args.output}")


if __name__ == "__main__":
    main()
