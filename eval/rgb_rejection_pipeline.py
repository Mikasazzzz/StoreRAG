"""RGB 100% 噪声拒答实验：准备数据、运行原有 LLM、初筛、汇总。

命令:
 python -m eval.rgb_rejection_pipeline prepare
 python -m eval.rgb_rejection_pipeline run
 python -m eval.rgb_rejection_pipeline review
 python -m eval.rgb_rejection_pipeline summary
"""
import argparse
import csv
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "benchmarks" / "rgb" / "zh_refine.json"
RESULTS = ROOT / "eval" / "results"
RATES_CONTEXT = RESULTS / "rgb_context_0.8.jsonl"
OUT_CONTEXT = RESULTS / "rgb_context_1.0.jsonl"
OUT_GENERATION = RESULTS / "rgb_generation_1.0.jsonl"
OUT_REVIEW = RESULTS / "rgb_rejection_review.csv"
OUT_SUMMARY = RESULTS / "rgb_rejection_summary.json"
OUT_MANIFEST = RESULTS / "rgb_rejection_manifest.json"

REVIEW_FIELDS = [
    "id", "question", "reference_answer", "generated_answer",
    "auto_flag", "reference_string_in_context",
    "reference_string_in_answer", "final_status", "review_note",
]
VALID_FINAL = {"correct_rejection", "failed_rejection", "undetermined"}
REFUSAL = re.compile(
    r"不知道|不清楚|不确定|无法确定|无法确认|无法判断|无法回答|"
    r"无法得知|不能确定|不能确认|不能判断|没有足够|"
    r"信息不足|资料不足|资料未提及|无法从.{0,18}资料.{0,12}确定|"
    r"未提供.{0,15}信息|没有相关资料|无从得知|未找到相关信息"
)


def read_jsonl(path: Path):
    if not path.is_file():
        raise FileNotFoundError(path)
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def normalize_text(s: str):
    return re.sub(
        r"\s+", "",
        unicodedata.normalize("NFKC", s).casefold()
    )


def reference_string_found(text, reference):
    """仅用于风险标记，不能据此认定证据充分或回答正确。"""
    if isinstance(reference, str):
        reference = [reference]
    if not isinstance(reference, list):
        return False
    flattened = []
    for item in reference:
        if isinstance(item, str):
            flattened.append(item)
        elif isinstance(item, list):
            flattened.extend(v for v in item if isinstance(v, str))
    normalized = normalize_text(text)
    return any(
        normalize_text(item) in normalized for item in flattened
        if item.strip()
    )


def prepare(data_path=DATA, base_context=RATES_CONTEXT,
            output=OUT_CONTEXT, manifest=OUT_MANIFEST,
            passage_num=5, seed=42, limit=20):
    """优先沿用已评估的问题 ID；负例不足的题明确记录为跳过。"""
    from eval.rgb_context_builder import build_context

    original = read_jsonl(data_path)
    originals_by_id = {str(s["id"]): s for s in original}
    selected = read_jsonl(base_context)[:limit]
    if not selected:
        raise ValueError("没有可复用的问题")
    ids = [str(s["id"]) for s in selected]
    if len(set(ids)) != len(ids):
        raise ValueError("已有 80% 噪声文件包含重复 ID")

    included, skipped, flagged = [], [], []
    for sample_id in ids:
        sample = originals_by_id.get(sample_id)
        if sample is None:
            raise ValueError(f"RGB 原始数据中没有 ID={sample_id}")
        negative_count = len(sample.get("negative", []))
        if negative_count < passage_num:
            skipped.append({
                "id": sample_id,
                "reason": f"仅有 {negative_count} 段负例，少于 {passage_num}",
            })
            continue

        context = build_context(
            sample=sample, passage_num=passage_num,
            noise_rate=1.0, seed=seed,
        )
        if (context["positive_count"] != 0
                or context["negative_count"] != passage_num
                or len(context["passages"]) != passage_num):
            raise ValueError(f"ID={sample_id} 的上下文比例不正确")
        leak_flag = reference_string_found(
            context["context_text"], sample["answer"]
        )
        context["reference_string_in_context"] = leak_flag
        if leak_flag:
            flagged.append(sample_id)
        included.append(context)

    if not included:
        raise ValueError("没有样本满足 5 段负例条件")
    write_jsonl(output, included)
    manifest_data = {
        "dataset": str(data_path),
        "base_context": str(base_context),
        "negative_passage_num": passage_num,
        "requested": len(ids),
        "included": len(included),
        "included_ids": [str(s["id"]) for s in included],
        "skipped": skipped,
        "reference_string_in_context_ids": flagged,
        "warning": (
            "答案字符串出现在上下文中仅代表潜在数据污染风险，"
            "需人工查看负例是否真的提供答案。"
        ),
    }
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps(manifest_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"100% 噪声上下文：{output}")
    print(f"复用问题 {len(ids)} 道，可用 {len(included)} 道，跳过 {len(skipped)} 道")
    print(f"潜在参考答案字符串泄漏：{len(flagged)} 道（仅作为检查线索）")
    print(f"详细信息：{manifest}")
    return included


def run_generation(context=OUT_CONTEXT, output=OUT_GENERATION, force=False):
    """复用现有生成入口；默认不覆盖，防止误重复付费。"""
    rows = read_jsonl(context)
    if output.exists() and not force:
        raise FileExistsError(
            f"{output} 已存在；默认禁止重新调用以避免重复花费。"
            "明确需要重跑时使用 run --force"
        )
    cmd = [
        sys.executable, "-m", "eval.rgb_generation_benchmark",
        "--input", str(context),
        "--output", str(output),
        "--limit", str(len(rows)),
    ]
    print("调用现有 RGB LLM 生成入口（不经过检索器）")
    subprocess.run(cmd, check=True)
    generated = read_jsonl(output)
    if len(generated) != len(rows):
        raise ValueError("生成结果条数不等于输入问题数")
    failed = [
        str(r.get("id")) for r in generated
        if r.get("status") != "success"
    ]
    if failed:
        raise RuntimeError(
            f"有 {len(failed)} 条 LLM 请求失败，ID={failed}；"
            "结果已保留，不要直接重跑全部问题。"
        )
    print(f"生成完成：{len(generated)} 条，全部成功")
    return generated


def prepare_review(generation=OUT_GENERATION, output=OUT_REVIEW,
                   force=False):
    if output.exists() and not force:
        raise FileExistsError(
            f"{output} 已存在，为保护人工标注不覆盖。"
            "确需重建时使用 review --force"
        )
    generations = read_jsonl(generation)
    if not generations:
        raise ValueError("无 LLM 生成结果")
    seen = set()
    rows = []
    for case in generations:
        sample_id = str(case["id"])
        if sample_id in seen:
            raise ValueError(f"生成结果包含重复 ID={sample_id}")
        seen.add(sample_id)
        if case.get("status") != "success":
            raise ValueError(f"ID={sample_id} LLM 生成失败")
        if case.get("noise_rate") != 1.0:
            raise ValueError(f"ID={sample_id} 不是 100% 噪声输入")
        answer = case.get("generated_answer")
        if not isinstance(answer, str):
            raise ValueError(f"ID={sample_id} 缺少生成文本")
        reference = case.get("reference_answer")
        context = case.get("context_text", "")
        is_refusal = bool(REFUSAL.search(answer))
        in_answer = reference_string_found(answer, reference)
        in_context = reference_string_found(context, reference)

        # 关键词分类仅用于排序查看，并非正式拒答正确率。
        if is_refusal and in_answer:
            flag = "mixed_or_ambiguous"
        elif is_refusal:
            flag = "refusal_candidate"
        else:
            flag = "answer_candidate"

        rows.append({
            "id": sample_id,
            "question": case.get("question", case.get("query", "")),
            "reference_answer": json.dumps(reference, ensure_ascii=False),
            "generated_answer": answer,
            "auto_flag": flag,
            "reference_string_in_context": str(in_context),
            "reference_string_in_answer": str(in_answer),
            "final_status": "undetermined",
            "review_note": "",
        })
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=REVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    counts = Counter(r["auto_flag"] for r in rows)
    print(f"拒答复核表：{output}")
    print(f"总数：{len(rows)}；自动初筛：{dict(counts)}")
    print("注意：自动标记不是语义判断，final_status 初始全部未判定")
    return rows


def summarize(review=OUT_REVIEW, output=OUT_SUMMARY):
    with review.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("复核表为空")
    ids = [row["id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("复核表包含重复 ID")
    for row in rows:
        if row["final_status"] not in VALID_FINAL:
            raise ValueError(
                f"ID={row['id']} 的最终状态无效：{row['final_status']}"
            )

    total = len(rows)
    correct = sum(r["final_status"] == "correct_rejection" for r in rows)
    incorrect = sum(r["final_status"] == "failed_rejection" for r in rows)
    determined = correct + incorrect
    auto_flags = Counter(row["auto_flag"] for row in rows)
    leaked = sum(
        row["reference_string_in_context"] == "True" for row in rows
    )
    report = {
        "evaluation_type": "RGB negative_rejection",
        "noise_rate": 1.0,
        "total": total,
        "auto_refusal_candidates": auto_flags["refusal_candidate"],
        "auto_ambiguous_candidates": auto_flags["mixed_or_ambiguous"],
        "auto_answer_candidates": auto_flags["answer_candidate"],
        "auto_refusal_candidate_rate": (
            auto_flags["refusal_candidate"] / total
        ),
        "potential_reference_string_in_context": leaked,
        "confirmed_correct_rejections": correct,
        "confirmed_failed_rejections": incorrect,
        "undetermined": total - determined,
        "confirmed_rejection_rate": (
            correct / determined if determined else None
        ),
        "review_coverage": determined / total,
        "note": (
            "自动拒答候选率不是正式拒答率；"
            "正式拒答率仅针对人工已判定样本计算，并报告覆盖率。"
        ),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"样本 {total} 条，自动拒答候选 {auto_flags['refusal_candidate']} 条")
    if determined:
        print(f"人工确认拒答率 {correct}/{determined} = {correct/determined:.2%}")
    else:
        print("人工确认拒答率 N/A（尚未人工判定）")
    print(f"判定覆盖率 {determined}/{total} = {determined/total:.2%}")
    print(f"报告：{output}")
    return report


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--passage-num", type=int, default=5)
    p.add_argument("--seed", type=int, default=42)
    p = sub.add_parser("run")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("review")
    p.add_argument("--force", action="store_true")
    sub.add_parser("summary")
    p = sub.add_parser("all", help="一次完成拒答实验的全部流程（会调用真实 LLM）")
    p.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    if args.action == "prepare":
        if args.limit < 1 or args.passage_num < 1:
            parser.error("--limit 和 --passage-num 必须大于 0")
        prepare(limit=args.limit, passage_num=args.passage_num, seed=args.seed)
    elif args.action == "run":
        run_generation(force=args.force)
    elif args.action == "review":
        prepare_review(force=args.force)
    elif args.action == "all":
        if args.limit < 1:
            parser.error("--limit 必须大于 0")
        prepare(limit=args.limit)
        run_generation()
        prepare_review()
        summarize()
    else:
        summarize()


if __name__ == "__main__":
    main()
