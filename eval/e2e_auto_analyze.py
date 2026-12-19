"""KnowFlow End-to-End 自动分析：Basic vs Agentic（不请求模型、不手工打分）。

依赖：仅 Python 标准库。
输入：eval/comparison_runner.py 生成的 e2e_10.json。
使用方法：
  python -m eval.e2e_auto_analyze --input eval/results/e2e_10.json \
      --output eval/results/e2e_10_analysis.json

统计说明：关键词覆盖率 ≠ 答案正确率；拒答迹象 ≠ 独立核实的拒答正确率。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import unicodedata
from collections import defaultdict
from pathlib import Path

RAG_TYPES = ("basic", "agentic")
# 只用于数据集指定“应拒答”题目的表面拒答识别；不可当语义正确率。
ABSTAIN_PATTERNS = (
    r"不知道", r"无法", r"不能确定", r"无法确定", r"不清楚",
    r"未知", r"未提供", r"没有提供", r"未找到", r"没有找到",
    r"资料不足", r"信息不足", r"无.*(?:记录|信息|依据|数据)",
    r"无法可靠", r"不包含", r"没有提到", r"缺少",
)

def normalize(value) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\s`*_]", "", value)

def contains_keyword(answer: str, keyword: str) -> bool:
    return normalize(keyword) in normalize(answer)

def may_be_abstention(answer: str) -> bool:
    return any(re.search(p, answer, flags=re.IGNORECASE) for p in ABSTAIN_PATTERNS)

def pct(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None

def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    vals = sorted(values)
    pos = (len(vals) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return round(vals[lo] + (vals[hi] - vals[lo]) * (pos - lo), 2)

def analyze(report: dict) -> dict:
    cases = report.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("输入必须是 comparison_runner.py 生成的非空报告")
    if not isinstance(report.get("summaries"), dict):
        raise ValueError("缺少 summaries 字段")
    rows = []
    per_rag = {kind: [] for kind in RAG_TYPES}
    paired = {
        "answerable_better_agentic": 0,
        "answerable_better_basic": 0,
        "answerable_tie": 0,
        "answerable_unpaired": 0,
        "abstention_both_detected": 0,
        "abstention_agentic_only": 0,
        "abstention_basic_only": 0,
        "abstention_neither_detected": 0,
        "abstention_unpaired": 0,
    }

    for i, case in enumerate(cases, 1):
        question = case.get("question", "")
        answerable = case.get("answerable")
        if not isinstance(answerable, bool):
            raise ValueError(f"第 {i} 题缺少布尔值 answerable")
        raw = case.get("results")
        if not isinstance(raw, dict):
            raise ValueError(f"第 {i} 题缺少 results")
        keywords = case.get("expected_keywords", [])
        if not isinstance(keywords, list):
            raise ValueError(f"第 {i} 题 expected_keywords 不是列表")
        candidates = {}
        for kind in RAG_TYPES:
            r = raw.get(kind, {})
            answer = r.get("answer") or ""
            success = (r.get("error") is None and bool(answer.strip()))
            hits = [kw for kw in keywords if contains_keyword(answer, kw)] if success else []
            coverage = (len(hits) / len(keywords)) if (success and keywords and answerable) else None
            abstention = may_be_abstention(answer) if success else None
            row = {
                "id": str(i),
                "question": question,
                "expected_answer": case.get("expected_answer"),
                "answerable_by_test_design": answerable,
                "rag_type": kind,
                "status": "success" if success else "failed",
                "error": r.get("error"),
                "answer": answer,
                "keyword_hits": hits,
                "keyword_coverage": round(coverage, 4) if coverage is not None else None,
                "appears_to_abstain": abstention,
                "source_count": r.get("source_count"),
                "server_duration_ms": r.get("server_duration_ms"),
                "request_duration_ms": r.get("request_duration_ms"),
                "retrieval_retries": r.get("retrieval_retries"),
                "generation_retries": r.get("generation_retries"),
                "agentic_internal_is_grounded": r.get("is_grounded"),
            }
            rows.append(row)
            per_rag[kind].append(row)
            candidates[kind] = row

        a, b = candidates["basic"], candidates["agentic"]
        if a["status"] != "success" or b["status"] != "success":
            paired["answerable_unpaired" if answerable else "abstention_unpaired"] += 1
        elif answerable:
            ca, cb = a["keyword_coverage"], b["keyword_coverage"]
            if ca is None or cb is None:
                paired["answerable_unpaired"] += 1
            elif cb > ca:
                paired["answerable_better_agentic"] += 1
            elif cb < ca:
                paired["answerable_better_basic"] += 1
            else:
                paired["answerable_tie"] += 1
        else:
            sa, sb = a["appears_to_abstain"], b["appears_to_abstain"]
            if sa and sb:
                paired["abstention_both_detected"] += 1
            elif sb:
                paired["abstention_agentic_only"] += 1
            elif sa:
                paired["abstention_basic_only"] += 1
            else:
                paired["abstention_neither_detected"] += 1

    summary = {}
    for kind, group in per_rag.items():
        successful = [r for r in group if r["status"] == "success"]
        answerable = [r for r in successful if r["answerable_by_test_design"]]
        answerable_scored = [r for r in answerable if r["keyword_coverage"] is not None]
        unanswerable = [r for r in successful if not r["answerable_by_test_design"]]
        latencies = [float(r["request_duration_ms"]) for r in successful
                     if isinstance(r.get("request_duration_ms"), (int, float))]
        server_times = [float(r["server_duration_ms"]) for r in successful
                        if isinstance(r.get("server_duration_ms"), (int, float))]
        summary[kind] = {
            "total_cases": len(group),
            "success": len(successful),
            "failure": len(group) - len(successful),
            "answerable_success": len(answerable),
            "answerable_evaluated": len(answerable_scored),
            "avg_keyword_coverage": round(statistics.mean(
                [r["keyword_coverage"] for r in answerable_scored]), 4)
                if answerable_scored else None,
            "answerable_all_keywords_present": sum(
                r["keyword_coverage"] == 1.0 for r in answerable_scored),
            "unanswerable_success": len(unanswerable),
            "unanswerable_apparent_abstentions": sum(
                r["appears_to_abstain"] is True for r in unanswerable),
            "apparent_abstention_rate": pct(
                sum(r["appears_to_abstain"] is True for r in unanswerable),
                len(unanswerable)),
            "request_p50_ms": percentile(latencies, .5),
            "request_p95_ms": percentile(latencies, .95),
            "server_p50_ms": percentile(server_times, .5),
            "server_p95_ms": percentile(server_times, .95),
            "avg_retrieval_retries": round(statistics.mean([
                r["retrieval_retries"] or 0 for r in successful]), 3)
                if successful else None,
            "avg_generation_retries": round(statistics.mean([
                r["generation_retries"] or 0 for r in successful]), 3)
                if successful else None,
        }
    return {
        "notes": [
            "题目数和可回答性按照现有 Redis 数据集设计统计，必须确保在线知识库包含对应 Redis 资料。",
            "关键词覆盖与表面拒答迹象仅供无人工审核的自动初筛，绝不等于完整答案准确率。",
            "is_grounded 是 Agentic 工作流自身检查结果，不是独立忠实度真值。",
            "未保存检索上下文正文，不能独立计算端到端 Faithfulness。",
            "10 题属于小规模功能回归测试，结果不应外推为通用 RAG 精度。",
        ],
        "request_options": report.get("request_options"),
        "summary": summary,
        "paired_comparison": paired,
        "cases": rows,
    }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.input.exists():
        raise FileNotFoundError(args.input)
    report = json.loads(args.input.read_text(encoding="utf-8-sig"))
    result = analyze(report)
    if args.output.exists():
        raise FileExistsError(f"输出已存在，请更换 --output：{args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("===== KnowFlow End-to-End Auto Summary =====")
    for name, data in result["summary"].items():
        print(f"{name}: success={data['success']}/{data['total_cases']}; "
              f"keyword_coverage={data['avg_keyword_coverage']}; "
              f"apparent_abstention={data['unanswerable_apparent_abstentions']}/"
              f"{data['unanswerable_success']}; "
              f"P50={data['request_p50_ms']}ms; P95={data['request_p95_ms']}ms")
    print("paired:", result["paired_comparison"])
    print("Saved:", args.output)

if __name__ == "__main__":
    main()
