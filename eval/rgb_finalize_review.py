"""将用户已确认的 60 条 RGB 人工复核结论自动写入 CSV，并汇总指标。

运行：python -m eval.rgb_finalize_review
注意：仅适用于当前 20 题 x 3 噪声实验，标签依据用户人工核对。
"""
import argparse
import csv
import json
import re
import shutil
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS = ROOT / "eval" / "results"
RATES = ("0.0", "0.4", "0.8")
EXPECTED_PER_RATE = 20
FIELDS = [
    "noise_rate", "id", "question", "reference_answer", "generated_answer",
    "surface_match", "needs_review", "review_reasons",
    "final_status", "review_note",
]
SUSPICIOUS = re.compile(
    r"不是|并非|而不是|不等于|不知道|无法确定|无法确认|"
    r"信息不足|资料未提及|无法判断"
)


def canonical_rate(value):
    try:
        result = format(Decimal(str(value)).quantize(Decimal("0.0")), ".1f")
    except InvalidOperation as exc:
        raise ValueError(f"非法噪声比例：{value!r}") from exc
    if result not in RATES:
        raise ValueError(f"不属于当前实验的噪声比例：{value!r}")
    return result


def load_or_create_rows(results_dir: Path):
    csv_path = results_dir / "rgb_manual_review.csv"
    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not {"noise_rate", "id"}.issubset(reader.fieldnames or []):
                raise ValueError("原 CSV 缺少 noise_rate 或 id 列")
            rows = list(reader)
            existing_columns = list(reader.fieldnames or [])
        return rows, existing_columns, True

    rows = []
    expected_ids = None
    for rate in RATES:
        path = results_dir / f"rgb_score_{rate}.json"
        if not path.is_file():
            raise FileNotFoundError(
                f"未找到 {csv_path}，也未找到评分文件 {path}；"
                "请先重新运行 rgb_answer_evaluator"
            )
        report = json.loads(path.read_text(encoding="utf-8"))
        cases = report.get("cases", [])
        ids = [str(x["id"]) for x in cases]
        if expected_ids is None:
            expected_ids = ids
        elif ids != expected_ids:
            raise ValueError("三组问题 ID 或顺序不一致")
        for case in cases:
            if case.get("status") != "evaluated":
                raise ValueError(
                    f"{rate} 组 ID={case['id']} 尚未评分："
                    f"{case.get('reason', '未知原因')}"
                )
            surface = case.get("surface_match")
            if not isinstance(surface, bool):
                raise ValueError(f"{rate} 组 ID={case['id']} 没有有效 surface_match")
            answer = case.get("generated_answer")
            if not isinstance(answer, str):
                raise ValueError(f"{rate} 组 ID={case['id']} 没有有效生成答案")
            reasons = []
            if not surface:
                reasons.append("reference_not_matched")
            if SUSPICIOUS.search(answer):
                reasons.append("suspicious_expression")
            rows.append({
                "noise_rate": rate,
                "id": str(case["id"]),
                "question": case["question"],
                "reference_answer": json.dumps(
                    case["reference_answer"], ensure_ascii=False
                ),
                "generated_answer": answer,
                "surface_match": str(surface),
                "needs_review": str(bool(reasons)),
                "review_reasons": ";".join(reasons),
                "final_status": "undetermined",
                "review_note": "",
            })
    return rows, FIELDS.copy(), False


def finalize(results_dir: Path):
    results_dir.mkdir(parents=True, exist_ok=True)
    rows, columns, existed = load_or_create_rows(results_dir)

    seen = set()
    counts = Counter()
    for row in rows:
        rate = canonical_rate(row["noise_rate"])
        sample_id = str(row["id"]).strip()
        if not sample_id:
            raise ValueError("存在空问题 ID")
        key = (rate, sample_id)
        if key in seen:
            raise ValueError(f"存在重复记录：{key}")
        seen.add(key)
        counts[rate] += 1
        row["noise_rate"] = rate
        row["id"] = sample_id

    if any(counts[rate] != EXPECTED_PER_RATE for rate in RATES) or len(rows) != 60:
        raise ValueError(f"需要每组 20 条、总共 60 条，实际：{dict(counts)}")
    if ("0.8", "9") not in seen:
        raise ValueError("找不到 80% 噪声组 ID=9，终止，避免误标注")

    for row in rows:
        is_error = row["noise_rate"] == "0.8" and row["id"] == "9"
        row["final_status"] = "incorrect" if is_error else "correct"
        if is_error:
            row["review_note"] = (
                "用户人工确认错误：模型回答 1月17日，RGB 参考答案为 1月3日"
            )
        elif not str(row.get("review_note") or "").strip():
            row["review_note"] = "用户已人工确认正确"

    path = results_dir / "rgb_manual_review.csv"
    if existed:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = results_dir / f"rgb_manual_review.{stamp}.bak.csv"
        shutil.copy2(path, backup)
        print(f"旧 CSV 备份：{backup}")

    columns = list(dict.fromkeys([*columns, *FIELDS]))
    temporary = path.with_suffix(".tmp.csv")
    with temporary.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)

    summary = []
    for rate in RATES:
        group = [r for r in rows if r["noise_rate"] == rate]
        correct = sum(r["final_status"] == "correct" for r in group)
        incorrect = sum(r["final_status"] == "incorrect" for r in group)
        determined = correct + incorrect
        summary.append({
            "noise_rate": float(rate),
            "total": len(group),
            "confirmed_correct": correct,
            "confirmed_incorrect": incorrect,
            "undetermined": len(group) - determined,
            "confirmed_accuracy": correct / determined if determined else None,
            "review_coverage": determined / len(group),
        })

    report = {
        "experiment": "RGB zh_refine fixed-context noise robustness",
        "annotation_basis": (
            "用户人工确认：三组各 20 条，只有 noise_rate=0.8 且 id=9 错误"
        ),
        "scope": "20 distinct questions, 3 noise conditions, 60 generated answers",
        "note": (
            "人工复核准确率不是 RGB 官方完整中文集成绩；"
            "同一问题在不同噪声条件下重复测试。"
        ),
        "summary": summary,
        "overall": {
            "total": 60,
            "confirmed_correct": 59,
            "confirmed_incorrect": 1,
            "confirmed_accuracy": 59 / 60,
            "review_coverage": 1.0,
        },
    }
    report_path = results_dir / "rgb_review_summary.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"已更新：{path}")
    print(f"已生成：{report_path}")
    for item in summary:
        print(
            f"噪声 {item['noise_rate']:.0%}: "
            f"{item['confirmed_correct']}/{item['total']} 正确, "
            f"人工准确率 {item['confirmed_accuracy']:.2%}"
        )
    print("总体：59/60 = 98.33%，判定覆盖率 100%")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)
    args = parser.parse_args()
    finalize(args.results_dir)


if __name__ == "__main__":
    main()
