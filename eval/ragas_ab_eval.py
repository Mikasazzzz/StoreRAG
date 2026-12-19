"""KnowFlow: 用 RAGAS 0.4.4 补评既有 Prompt A/B 答案。

指标：
  1. Faithfulness：response 对已保存的 context_text 的证据忠实度。
  2. FactualCorrectness (F1)：response 与参考答案之间的事实重合度。

只复用 JSONL，不重新生成答案、也不调用 FAISS / BGE。
RGB 原始 reference_answer 是短词项，不是事实完备的标准答案：
FactualCorrectness 会基于参考词项构造简短参考答案并明确标注局限。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

DEFAULT_INPUT = Path("eval/results/llm_ab_20.jsonl")
DEFAULT_OUTPUT = Path("eval/results/ragas_ab_20.jsonl")
DOC_HEADER = re.compile(r"(?m)^\[文档\d+(?:[:：][^\]\n]*)?\][ \t]*\r?$")
# 来自旧实验的具体样本问题：只标记，不篡改或删除原始结果。
QUALITY_FLAGS = {
    ("ab", "1"): "RCEP 参考词项不足以完整区分成员与受邀国家；上下文含早期 10+6 资料",
    ("ab", "19"): "年份证据可能不一致；需区分 2022 与 2023 的 1 月 5 日",
}
METRICS = ("faithfulness", "factual_correctness")


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError(f"找不到输入文件：{path}")
    rows = []
    seen = set()
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{line_no} 必须为 JSON 对象")
        for field in ("task", "id", "condition", "question", "context_text", "generated_answer"):
            if field not in row:
                raise ValueError(f"{path}:{line_no} 缺少字段 {field}")
        key = (str(row["task"]), str(row["id"]), str(row["condition"]))
        if key in seen:
            raise ValueError(f"{path}:{line_no} 有重复任务键 {key}")
        seen.add(key)
        if row.get("status") != "success" or not str(row["generated_answer"]).strip():
            # 避免把失败调用当作有答案的样本。
            raise ValueError(f"{path}:{line_no} 不是成功的有效生成记录")
        if not str(row["question"]).strip() or not str(row["context_text"]).strip():
            raise ValueError(f"{path}:{line_no} 问题或检索资料为空")
        rows.append(row)
    if not rows:
        raise ValueError(f"{path} 没有样本")
    return rows


def split_contexts(text: str) -> list[str]:
    """从 '[文档1]\\n正文\\n\\n[文档2]\\n正文' 还原真实独立检索段落。"""
    matches = list(DOC_HEADER.finditer(text))
    if not matches:
        return [text.strip()] if text.strip() else []
    pieces = []
    prefix = text[:matches[0].start()].strip()
    if prefix:
        pieces.append(prefix)
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.end():end].strip()
        if body:
            # 带回原文档标识，便于 RAGAS 处理引用表述。
            pieces.append(m.group().strip() + "\n" + body)
    return pieces


def choose_alternative(items: list) -> str:
    """RGB 的内层 list 表示同一答案的不同形式（OR），不是多个必答事实。"""
    nonempty = [str(x).strip() for x in items if str(x).strip()]
    if not nonempty:
        raise ValueError("参考答案候选为空")
    # 优先自然文字形式（如 '131万' 而不是纯数字 '1313851'）。
    return min(nonempty, key=lambda s: (s.isdigit(), len(s)))


def build_reference(raw: Any, question: str | None = None) -> tuple[str, str]:
    """返回 (reference string, 质量标记)；绝不把关键词冒充完整人工真值。"""
    if isinstance(raw, str):
        value = raw.strip()
        if not value:
            raise ValueError("参考答案为空")
        return value, "text_reference"
    if isinstance(raw, list):
        selected = []
        has_alternatives = False
        for item in raw:
            if isinstance(item, list):
                selected.append(choose_alternative(item))
                has_alternatives = True
            elif item is not None and str(item).strip():
                selected.append(str(item).strip())
        if not selected:
            raise ValueError("RGB 参考关键词为空")
        # FactualCorrectness 只有 response/reference 输入。RGB 原参考项常只是“90”“12人”，
        # 直接传入会失去语义主题，因此用原始问题补足语境；没有补充任何新的事实。
        answer_text = "、".join(selected)
        if question and question.strip():
            topic = re.sub(r"[？?。\s]+$", "", question.strip())
            answer_text = topic + "：" + answer_text + "。"
        elif len(selected) > 1:
            answer_text = "参考答案要点：" + answer_text + "。"
        if len(selected) == 1:
            return answer_text, "rgb_keyword_short_or_alias" if has_alternatives else "rgb_keyword_short"
        return answer_text, "rgb_keyword_set_incomplete"
    raise ValueError(f"参考答案类型不支持：{type(raw).__name__}")


def prep_inputs(paths: list[Path], limit: int | None = None) -> list[dict]:
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须 >= 1（按不同问题计数，不是生成条数）")
    cases = []
    raw_seen = set()
    for path in paths:
        for row in read_jsonl(path):
            key = (str(row["task"]), str(row["id"]), str(row["condition"]))
            if key in raw_seen:
                raise ValueError(f"跨文件重复样本 {key}")
            raw_seen.add(key)
            reference, ref_quality = build_reference(row.get("reference_answer"), question=row["question"])
            contexts = split_contexts(row["context_text"])
            if not contexts:
                raise ValueError(f"{key} 无有效检索上下文")
            cases.append({
                "task": key[0], "id": key[1], "condition": key[2],
                "question": row["question"], "answer": row["generated_answer"],
                "contexts": contexts, "reference": reference,
                "reference_quality": ref_quality,
                "quality_flag": QUALITY_FLAGS.get((key[0], key[1])),
                "llm_model": row.get("llm_model"),
            })
    # 恢复原始样本顺序；--limit 按问题分组，A/B 必须一起保留。
    if limit is not None:
        kept = set()
        filtered = []
        for row in cases:
            key = (row["task"], row["id"])
            if key not in kept and len(kept) >= limit:
                continue
            kept.add(key)
            filtered.append(row)
        cases = filtered
    # 对于 A/B 两路，核对控制变量：相同 question、contexts。
    by_pair = defaultdict(dict)
    for row in cases:
        if row["task"] == "ab":
            by_pair[row["id"]][row["condition"]] = row
    for case_id, pair in by_pair.items():
        if "A" in pair and "B" in pair:
            a, b = pair["A"], pair["B"]
            if a["question"] != b["question"] or a["contexts"] != b["contexts"]:
                raise ValueError(f"AB id={case_id} 不是同一问题/上下文，不可直接比较")
    return cases


def digest_input(case: dict, metric: str, config: dict) -> str:
    payload = {
        "task": case["task"], "id": case["id"], "condition": case["condition"],
        "question": case["question"], "answer": case["answer"],
        "contexts": case["contexts"], "reference": case["reference"],
        "metric": metric, "config": config,
    }
    packed = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(packed.encode("utf-8")).hexdigest()


def latest_results(path: Path) -> dict:
    latest = {}
    if not path.is_file():
        return latest
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        key = (record["task"], str(record["id"]), record["condition"], record["metric"])
        latest[key] = record
    return latest


def normalize_score(result: Any) -> float:
    raw = getattr(result, "value", result)
    score = float(raw)
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError(f"RAGAS 返回非法分数：{raw!r}")
    return round(score, 6)


def construct_ragas(judge_model: str, base_url: str, api_key: str,
                    atomicity: str, coverage: str, adapter: str):
    """只在真正评分时加载 RAGAS，dry-run 不需要安装依赖或 API Key。"""
    try:
        import ragas
        from ragas.llms import llm_factory
        from ragas.metrics.collections import Faithfulness, FactualCorrectness
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError(
            "缺少 RAGAS 依赖。先执行：python -m pip install 'ragas==0.4.4' 'openai>=1.0'"
        ) from exc

    version = ragas.__version__
    if not version.startswith("0.4."):
        raise RuntimeError(f"当前 RAGAS 版本为 {version}；本脚本适配 0.4.x，建议安装 ragas==0.4.4")
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=120.0, max_retries=2)
    llm = llm_factory(judge_model, provider="openai", client=client, adapter=adapter)
    metrics = {
        "faithfulness": Faithfulness(llm=llm),
        "factual_correctness": FactualCorrectness(
            llm=llm, mode="f1", atomicity=atomicity, coverage=coverage
        ),
    }
    return metrics, version


def score_one(metric: str, case: dict, scorer) -> float:
    if metric == "faithfulness":
        result = scorer.score(
            user_input=case["question"],
            response=case["answer"],
            retrieved_contexts=case["contexts"],
        )
    elif metric == "factual_correctness":
        result = scorer.score(
            response=case["answer"],
            reference=case["reference"],
        )
    else:
        raise ValueError(f"不支持的指标：{metric}")
    return normalize_score(result)


def execute(cases: list[dict], output: Path, config: dict,
            scorers: dict, resume: bool = False) -> dict:
    """每个（问题、A/B、指标）独立追加写盘；成功项不会重复花钱。"""
    if output.exists() and not resume:
        raise FileExistsError(f"{output} 已存在；请改文件名或加 --resume")
    output.parent.mkdir(parents=True, exist_ok=True)
    existing = latest_results(output)
    # 防止 resume 后重复追加已评估的旧配置。
    for case in cases:
        for metric in METRICS:
            key = (case["task"], case["id"], case["condition"], metric)
            prev = existing.get(key)
            if prev and prev.get("input_fingerprint") != digest_input(case, metric, config):
                raise ValueError(
                    f"续跑配置或输入变化：{key}。请使用新的 --output，不要混用不同裁判模型/参考答案"
                )
    summary = {"new_success": 0, "new_failed": 0, "skipped_success": 0}
    total = len(cases) * len(METRICS)
    with output.open("a", encoding="utf-8") as stream:
        for i, case in enumerate(cases, 1):
            for metric in METRICS:
                key = (case["task"], case["id"], case["condition"], metric)
                old = existing.get(key)
                if old is not None and old.get("status") == "success":
                    summary["skipped_success"] += 1
                    continue
                started = time.perf_counter()
                try:
                    score = score_one(metric, case, scorers[metric])
                    error = None
                    summary["new_success"] += 1
                except Exception as exc:
                    score = None
                    error = f"{type(exc).__name__}: {exc}"[:600]
                    summary["new_failed"] += 1
                record = {
                    "task": case["task"], "id": case["id"],
                    "condition": case["condition"], "metric": metric,
                    "question": case["question"],
                    "score": score,
                    "status": "success" if error is None else "failed",
                    "error": error, "duration_ms": round((time.perf_counter()-started)*1000, 2),
                    "reference": case["reference"] if metric == "factual_correctness" else None,
                    "reference_quality": case["reference_quality"],
                    "quality_flag": case["quality_flag"],
                    "context_count": len(case["contexts"]),
                    "generation_model": case.get("llm_model"),
                    "judge_model": config["judge_model"],
                    "ragas_version": config["ragas_version"],
                    "input_fingerprint": digest_input(case, metric, config),
                }
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                stream.flush()
                print(f"[{(i-1)*2 + METRICS.index(metric)+1}/{total}] "
                      f"{case['task']}:{case['id']}:{case['condition']} {metric} "
                      f"-> {score if score is not None else 'FAILED'}", flush=True)
    return summary


def calc_stats(records: list[dict], metric: str, skip_flagged: bool) -> dict:
    subset = [
        x for x in records if x["metric"] == metric
        and (not skip_flagged or not x.get("quality_flag"))
    ]
    success = [x for x in subset if x["status"] == "success" and x.get("score") is not None]
    values = [x["score"] for x in success]
    return {
        "count": len(subset),
        "scored": len(success),
        "failed": len(subset)-len(success),
        "mean": round(statistics.mean(values), 6) if values else None,
        "median": round(statistics.median(values), 6) if values else None,
    }


def summarize(path: Path) -> dict:
    records = list(latest_results(path).values())
    groups = defaultdict(list)
    for r in records:
        groups[f"{r['task']}:{r['condition']}"].append(r)

    by_group = {}
    for key, group in sorted(groups.items()):
        by_group[key] = {
            metric: {
                "all": calc_stats(group, metric, skip_flagged=False),
                "without_flagged_cases": calc_stats(group, metric, skip_flagged=True),
            }
            for metric in METRICS
        }

    paired = {}
    by_case = defaultdict(dict)
    for r in records:
        if r["task"] == "ab" and r["status"] == "success":
            by_case[(r["id"], r["metric"])][r["condition"]] = r
    for metric in METRICS:
        delta = []
        delta_clean = []
        for (case_id, m), pair in by_case.items():
            if m != metric or not ("A" in pair and "B" in pair):
                continue
            a, b = pair["A"]["score"], pair["B"]["score"]
            diff = b - a
            delta.append(diff)
            if not pair["A"].get("quality_flag") and not pair["B"].get("quality_flag"):
                delta_clean.append(diff)

        def paired_stats(diffs: list[float]) -> dict:
            return {
                "pairs": len(diffs),
                "b_higher": sum(x > 0.000001 for x in diffs),
                "a_higher": sum(x < -0.000001 for x in diffs),
                "tie": sum(abs(x) <= 0.000001 for x in diffs),
                "mean_b_minus_a": round(statistics.mean(diffs), 6) if diffs else None,
            }

        paired[metric] = {
            "all": paired_stats(delta),
            "without_flagged_cases": paired_stats(delta_clean),
        }

    return {
        "metric_names": list(METRICS),
        "notice": (
            "Faithfulness 是答案各声明对固定上下文的支持率；"
            "FactualCorrectness (F1) 是答案与参考内容的事实重合度。"
            "RGB reference_answer 多数为简短关键词，因此 FactualCorrectness 结果仅是"
            "“对短参考答案的 RAGAS F1”，不是完整事实真值评测。"
            "同模型裁判仍可能有偏差。"
        ),
        "count_records": len(records),
        "by_group": by_group,
        "ab_paired": paired,
        "flagged_cases": [
            {"task": r["task"], "id": r["id"], "note": r["quality_flag"]}
            for r in records if r.get("quality_flag") and r["metric"] == "faithfulness"
        ],
    }


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, nargs="+", default=[DEFAULT_INPUT],
                   help="已有 JSONL，可追加多个不同任务的结果文件")
    p.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    p.add_argument("--limit", type=int, default=None,
                   help="按不同问题数限制；例如 --limit 1 处理第一个问题的 A/B 两个版本")
    p.add_argument("--atomicity", choices=("low", "high"), default="low")
    p.add_argument("--coverage", choices=("low", "high"), default="low")
    p.add_argument("--judge-model", default=None, help="默认读取 app.core.config LLM_MODEL")
    p.add_argument("--judge-base-url", default=None, help="默认读取 LLM_BASE_URL")
    p.add_argument("--adapter", choices=("instructor", "litellm"), default="instructor")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="只校验数据，不联网、不要求安装 RAGAS")
    p.add_argument("--summary-only", action="store_true", help="只重算已有评分文件的摘要")
    return p.parse_args()


def main():
    args = parse_args()
    if args.summary_only:
        if not args.output.exists():
            raise FileNotFoundError(args.output)
        report = summarize(args.output)
    else:
        cases = prep_inputs(args.input, args.limit)
        print(f"输入问题/版本={len(cases)} 条，RAGAS 指标任务={len(cases)*2} 个")
        print("reference 质量类型：",
              dict(Counter(case["reference_quality"] for case in cases)))
        if args.dry_run:
            for case in cases[:4]:
                print(f"  {case['task']}:{case['id']}:{case['condition']} "
                      f"上下文 {len(case['contexts'])} 段，参考={case['reference'][:100]!r}")
            print("dry-run 完成；未调用 LLM，也未创建结果文件。")
            return

        from app.core.config import get_settings
        settings = get_settings()
        api_key = settings.LLM_API_KEY
        judge_model = args.judge_model or settings.LLM_MODEL
        base_url = args.judge_base_url or settings.LLM_BASE_URL
        if not api_key:
            raise ValueError("请先在 KnowFlow 的 .env 中设置 LLM_API_KEY")
        if not base_url:
            raise ValueError("请在 .env 中设置 LLM_BASE_URL，或传入 --judge-base-url")
        scorers, version = construct_ragas(
            judge_model, base_url, api_key, args.atomicity, args.coverage, args.adapter
        )
        config = {
            "judge_model": judge_model, "judge_base_url": base_url,
            "adapter": args.adapter, "ragas_version": version,
            "factual_mode": "f1", "atomicity": args.atomicity,
            "coverage": args.coverage, "reference_policy": "rgb_keyword_hints",
        }
        print(execute(cases, args.output, config, scorers, resume=args.resume))
        report = summarize(args.output)

    summary_path = args.output.with_name(args.output.stem + "_summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("汇总：", summary_path)
    for key, value in report["by_group"].items():
        print(key,
              "Faithfulness=", value["faithfulness"]["all"]["mean"],
              "FactualCorrectness(F1)=", value["factual_correctness"]["all"]["mean"],
              "(参考关键词存在局限)")


if __name__ == "__main__":
    main()
