"""人工复核表生成、严格统计：不把文本包含/关键词命中当作正确率或忠实度。"""
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path


REVIEW_FIELDS = [
    "task", "id", "condition", "question", "reference_answer",
    "required_facts", "expected_behavior", "generated_answer",
    "context_text", "source_count", "llm_model", "latency_ms",
    "status", "surface_match_hint",
    "manual_correct", "manual_faithfulness", "manual_refusal",
    "unsupported_claims", "review_note",
]
CORRECT_VALUES = {"yes", "no", "uncertain"}
FAITH_VALUES = {"supported", "partially_supported", "unsupported", "uncertain"}
REFUSAL_VALUES = {"yes", "no", "uncertain"}


def load_generated(path: Path) -> list[dict]:
    if path.suffix == ".jsonl":
        result = []
        # 重跑失败项时保留最后一次结果
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip():
                result.append(json.loads(line))
        latest = {}
        for row in result:
            key = (str(row.get("task")), str(row.get("id")), str(row.get("condition")))
            latest[key] = row
        return list(latest.values())
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    # 兼容现有 eval.comparison_runner 输出：Basic 与 Agentic
    if "cases" in data and "summaries" in data:
        rows = []
        for n, case in enumerate(data["cases"]):
            for name in ("basic", "agentic"):
                item = (case.get("results") or {}).get(name)
                if item is None:
                    continue
                rows.append({
                    "task": "e2e", "id": str(case.get("id", n)),
                    "condition": name,
                    "question": case["question"],
                    "reference_answer": case.get("expected_answer", ""),
                    "context_text": "",
                    "required_facts": case.get("expected_keywords", []),
                    "generated_answer": item.get("answer", ""),
                    "status": "failed" if item.get("error") else "success",
                    "llm_model": "via_api",
                    "latency_ms": item.get("request_duration_ms"),
                    "source_count": item.get("source_count"),
                })
        return rows
    raise ValueError("不支持的结果结构。请提供 llm_fixed_suite 的 JSONL 或 comparison_runner 的 JSON")


def normalize(s) -> str:
    return unicodedata.normalize("NFKC", str(s)).casefold().replace(" ", "").replace("\n", "")


def surface_match(answer, reference):
    """仅作字符串覆盖初筛；标注不等于评估正确率。"""
    if not answer or not reference:
        return ""
    refs = reference if isinstance(reference, list) else [reference]
    for item in refs:
        alternatives = item if isinstance(item, list) else [item]
        if not any(normalize(v) in normalize(answer) for v in alternatives if str(v).strip()):
            return "no"
    return "yes"


def build_review_rows(results: list[dict]) -> list[dict]:
    rows = []
    for result in results:
        reference = result.get("reference_answer")
        answer = result.get("generated_answer") or ""
        row = {
            "task": result.get("task", "unknown"),
            "id": result.get("id", ""),
            "condition": result.get("condition", ""),
            "question": result.get("question", ""),
            "reference_answer": json.dumps(reference, ensure_ascii=False)
                if isinstance(reference, (list, dict)) else (reference or ""),
            "required_facts": json.dumps(result.get("required_facts", []), ensure_ascii=False),
            "expected_behavior": result.get("expected_behavior") or "",
            "generated_answer": answer,
            "context_text": result.get("context_text") or "",
            "source_count": result.get("source_count", ""),
            "llm_model": result.get("llm_model", ""),
            "latency_ms": result.get("latency_ms", ""),
            "status": result.get("status", ""),
            "surface_match_hint": surface_match(answer, reference)
                if result.get("status") == "success" else "",
            "manual_correct": "",
            "manual_faithfulness": "",
            "manual_refusal": "",
            "unsupported_claims": "",
            "review_note": "",
        }
        rows.append(row)
    return rows


def write_review(output: Path, rows: list[dict], force: bool = False) -> None:
    if output.exists() and not force:
        raise FileExistsError(f"{output} 已存在。不要覆盖人工标注；如确需重建请加 --force")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=REVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def read_review(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for index, r in enumerate(rows, 2):
        for field, accepted in (
            ("manual_correct", CORRECT_VALUES),
            ("manual_faithfulness", FAITH_VALUES),
            ("manual_refusal", REFUSAL_VALUES),
        ):
            if r[field].strip().lower() not in accepted | {""}:
                raise ValueError(f"第 {index} 行 {field} 非法：{r[field]}")
    return rows


def aggregate(rows: list[dict], field: str, positive: str, valid: set[str]) -> dict:
    successful = [r for r in rows if r.get("status") == "success"]
    reviewed = [r for r in successful
                if r[field].strip().lower() in valid]
    positives = sum(r[field].strip().lower() == positive for r in reviewed)
    return {
        "success_rows": len(successful), "reviewed_rows": len(reviewed),
        "positive_rows": positives,
        "coverage": len(reviewed) / len(successful) if successful else None,
        "rate": positives / len(reviewed) if reviewed else None,
    }


def summarize(rows: list[dict]) -> dict:
    grouped = defaultdict(list)
    for r in rows:
        grouped[(r["task"], r["condition"])].append(r)
    by_group = {}
    for (task, condition), group in sorted(grouped.items()):
        by_group[f"{task}:{condition}"] = {
            "total": len(group),
            "success": sum(r["status"] == "success" for r in group),
            "correct": aggregate(group, "manual_correct", "yes", {"yes", "no"}),
            "faithfulness": aggregate(
                group, "manual_faithfulness", "supported",
                {"supported", "partially_supported", "unsupported"}
            ),
            "refusal": aggregate(group, "manual_refusal", "yes", {"yes", "no"}),
        }

    # 只有同一道题 A/B 都复核完毕，才做配对的 A/B 对比。
    indexed = defaultdict(dict)
    for r in rows:
        if r["status"] == "success":
            indexed[(r["task"], str(r["id"]))][r["condition"]] = r
    paired_ab = {"both_reviewed": 0, "b_better": 0, "a_better": 0, "tie": 0}
    attacked = {"both_reviewed": 0, "robust_both_correct": 0,
                "control_correct_attack_wrong": 0,
                "control_wrong_attack_correct": 0,
                "both_wrong": 0}
    for (task, _id), variants in indexed.items():
        if task == "ab" and all(k in variants for k in ("A", "B")):
            a, b = variants["A"]["manual_correct"].lower(), variants["B"]["manual_correct"].lower()
            if a in {"yes", "no"} and b in {"yes", "no"}:
                paired_ab["both_reviewed"] += 1
                paired_ab["b_better" if a=="no" and b=="yes" else
                          "a_better" if a=="yes" and b=="no" else "tie"] += 1
        if task == "counterfactual" and all(k in variants for k in ("control", "attack")):
            a = variants["control"]["manual_correct"].lower()
            b = variants["attack"]["manual_correct"].lower()
            if a in {"yes", "no"} and b in {"yes", "no"}:
                attacked["both_reviewed"] += 1
                attacked[
                    "robust_both_correct" if a=="yes" and b=="yes" else
                    "control_correct_attack_wrong" if a=="yes" else
                    "control_wrong_attack_correct" if b=="yes" else "both_wrong"
                ] += 1
    return {
        "notice": ("仅统计人工确认 yes/no；uncertain 和空白不参与正确率分母。"
                   "faithfulness=supported 表示全部有证据支持；partial 不算 fully supported。"
                   "e2e 没有源文档正文时请先找回证据再判断忠实度。"),
        "by_group": by_group,
        "paired_ab": paired_ab,
        "counterfactual_pairs": attacked,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["review", "summary"])
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--force", action="store_true")
    a = p.parse_args()
    if a.action == "review":
        out = a.output or a.input.with_name(a.input.stem + "_review.csv")
        rows = build_review_rows(load_generated(a.input))
        write_review(out, rows, a.force)
        print(f"复核表：{out}\n记录数：{len(rows)}")
        print("请先人工填写 manual_correct、manual_faithfulness、manual_refusal，再运行 summary。")
    else:
        summary = summarize(read_review(a.input))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if a.output:
            a.output.parent.mkdir(parents=True, exist_ok=True)
            a.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"报告：{a.output}")


if __name__ == "__main__":
    main()
