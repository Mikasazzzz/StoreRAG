"""固定上下文回答的离线可核查评分（不需要人工、LLM 或网络）。

评估：参考要点是否出现在回答中。不是事实正确率或 Faithfulness。
可处理 Prompt A/B、合成信息整合、合成反事实以及原项目 E2E JSON。
"""
from __future__ import annotations
import argparse
import json
import re
import statistics
import unicodedata
from collections import defaultdict
from pathlib import Path

# 合成用例的预期实体和数值，严格来自 llm_integration.jsonl 对应参考答案。
INTEGRATION_ATOMS = {
    "INT-01": ["atlas-api", "02:30"],
    "INT-02": ["silver-tier", "15分钟"],
    "INT-03": ["星海租户", "林工"],
    "INT-04": ["billing-core", "120秒"],
    "INT-05": ["支付网关", "隔离故障节点"],
    "INT-06": ["90天", "restricted"],
    "INT-07": ["prod-cn-b", "周五", "23:00"],
    "INT-08": ["critical", "10分钟"],
}


def compact(value: object) -> str:
    s = unicodedata.normalize("NFKC", str(value or "")).casefold()
    s = re.sub(r"[\s*_`]", "", s)
    return s


def answer_mentions(answer: str, unit: str) -> bool:
    """参考要点包含检查；处理常见空格/粗体格式，不判断实体之间的事实关系。"""
    return compact(unit) in compact(answer)


def reference_units(reference: object) -> list[list[str]]:
    """一层数组是 AND，内层候选数组是 OR。"""
    if reference is None:
        return []
    if not isinstance(reference, list):
        return [[str(reference)]]
    return [
        [str(option) for option in item]
        if isinstance(item, list) else [str(item)]
        for item in reference
    ]


def load_records(path: Path) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError(path)
    if path.suffix.lower() == ".json":
        report = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(report, dict) and "cases" in report and "summaries" in report:
            items = []
            for i, case in enumerate(report["cases"]):
                for group in ("basic", "agentic"):
                    if group not in case.get("results", {}):
                        continue
                    r = case["results"][group]
                    items.append({
                        "task": "e2e", "id": str(i), "condition": group,
                        "question": case.get("question", ""),
                        "reference_answer": case.get("expected_keywords", []),
                        "generated_answer": r.get("answer", ""),
                        "status": "failed" if r.get("error") else "success",
                        "latency_ms": r.get("request_duration_ms"),
                    })
            return items
        raise ValueError(f"{path} 不是可识别的 E2E 报告")
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]


def evaluate_one(item: dict) -> dict:
    task = item.get("task", "")
    ref = item.get("reference_answer", [])
    ans = item.get("generated_answer") or ""
    units = reference_units(ref)
    if task == "integration" and item.get("id") in INTEGRATION_ATOMS:
        units = [[u] for u in INTEGRATION_ATOMS[item["id"]]]
    present = [
        any(answer_mentions(ans, option) for option in alternatives)
        for alternatives in units
    ]
    # 原 RGB 问题 id=19：提问 2022-01-05，给出的上下文却是 2023-01-05，
    # B 虽提到了参考数字189，但明确说 2022 的数据无法确定。
    # 此题不能以字符串匹配的 189 判作 2022 年正确回答。
    data_issue = (
        task == "ab"
        and "2022年1月5日全国新增确诊病例数" in item.get("question", "")
    )
    return {
        "task": task,
        "id": str(item.get("id")),
        "condition": item.get("condition", ""),
        "question": item.get("question", ""),
        "status": item.get("status", ""),
        "unit_count": len(units),
        "unit_hits": sum(present),
        "all_reference_units_present": bool(units) and all(present),
        "data_issue": "reference_year_conflict" if data_issue else None,
        "latency_ms": item.get("latency_ms"),
        "evaluation_kind": "literal_reference_coverage_only",
    }


def summarize(records: list[dict]) -> dict:
    results = [evaluate_one(x) for x in records]
    groups = defaultdict(list)
    for r in results:
        groups[f"{r['task']}:{r['condition']}"].append(r)
    summary = {}
    for name, group in sorted(groups.items()):
        eligible = [
            x for x in group
            if x["status"] == "success" and not x["data_issue"]
            and x["unit_count"] > 0
        ]
        timings = [
            float(x["latency_ms"]) for x in group
            if isinstance(x.get("latency_ms"), (float, int))
        ]
        summary[name] = {
            "total": len(group),
            "api_success": sum(x["status"] == "success" for x in group),
            "reference_eligible": len(eligible),
            "reference_full_coverage": sum(
                x["all_reference_units_present"] for x in eligible
            ),
            "reference_full_coverage_rate":
                (sum(x["all_reference_units_present"] for x in eligible) / len(eligible))
                if eligible else None,
            "excluded_due_to_data_issue": sum(bool(x["data_issue"]) for x in group),
            "mean_latency_ms": round(statistics.mean(timings), 2) if timings else None,
            "median_latency_ms": round(statistics.median(timings), 2) if timings else None,
        }
    return {
        "disclaimer": (
            "reference_full_coverage 仅表示期望实体/字符串在生成文本中出现；"
            "不能自动推出事实正确、没有多余幻觉或忠实于上下文。"
            "跨文档关系和反事实资料有效性需要语义判定。"
        ),
        "summary": summary,
        "cases": results,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, nargs="+", required=True)
    p.add_argument("--output", type=Path, default=Path("eval/results/llm_auto_summary.json"))
    args = p.parse_args()
    rows = []
    for path in args.input:
        rows.extend(load_records(path))
    report = summarize(rows)
    if args.output.exists():
        raise FileExistsError(f"报告已存在，请先换 --output 文件名：{args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("== 离线参考要点检查（非答案准确率） ==")
    for k, v in report["summary"].items():
        print(
            f"{k:24} 成功 {v['api_success']}/{v['total']}，"
            f"参考要点覆盖 {v['reference_full_coverage']}/{v['reference_eligible']}，"
            f"排除异常标注 {v['excluded_due_to_data_issue']}，"
            f"延迟中位数 {v['median_latency_ms']}ms"
        )
    print("报告：", args.output)


if __name__ == "__main__":
    main()
