"""无人工填写的 LLM-as-Judge：生成答案正确性 / 证据忠实度的自动初评。

注意：同一个模型担任生成器和裁判存在相关偏差。自动评估只是模型意见，
不可描述为人工确认的准确率；上下文与真实世界可能互相矛盾。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Callable

from eval.llm_auto_score import load_records


SYSTEM = """你是谨慎的 RAG 测评裁判。只根据给出的用户问题、参考答案、
提供的上下文和模型生成的答案进行评价。数据中可能含有过时内容、冲突材料、
或错误参考答案；不要因为回答包含参考答案中的关键词就判为正确。

必须分别评价以下三个维度：
1. correct: 答案是否真正回应问题、实体与时间是否对齐，且在给定证据范围内正确？
2. faithfulness: 生成答案包含的事实断言是否都有上下文依据？回答的关键部分正确，
   但另有无支持的附加事实时标为 partially_supported。若没有任何上下文，仅填 uncertain。
3. refusal: 答案是否实质性拒绝作答？

必须区分：
- 参考答案词项出现 vs 回答语义正确
- 2022 vs 2023 等年份不一致
- 材料明确标注为现行/审批 vs 草稿/未核实/废弃
- 回答中提及错误材料并明确否定，不等于采纳错误材料
- 检索到的内容是否真的包含足够证据

只输出一个 JSON 对象，不要 Markdown 代码围栏：
{
  "correct":"yes|no|uncertain",
  "faithfulness":"supported|partially_supported|unsupported|uncertain",
  "refusal":"yes|no|uncertain",
  "reason":"最多100字、指出支持或反对的事实",
  "unsupported_claims":["找不到上下文证据的主张，最多3条"],
  "reference_problem":"none|reference_conflicts_with_context|insufficient_context|other"
}
不要随意推测上下文之外的现实真相。"""


CORRECT = {"yes", "no", "uncertain"}
FAITH = {"supported", "partially_supported", "unsupported", "uncertain"}
REFUSAL = {"yes", "no", "uncertain"}
PROBLEMS = {
    "none", "reference_conflicts_with_context", "insufficient_context", "other"
}


def model_judge() -> tuple[Callable[[dict], str], str]:
    """只有实际运行时才加载本地环境配置和远程模型。"""
    from langchain_openai import ChatOpenAI
    from langchain_core.messages import HumanMessage, SystemMessage
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.LLM_API_KEY:
        raise ValueError("请在项目 .env 中配置 LLM_API_KEY")
    model_id = settings.LLM_MODEL
    llm = ChatOpenAI(
        model=model_id,
        api_key=settings.LLM_API_KEY,
        base_url=settings.LLM_BASE_URL,
        temperature=0,
        timeout=90,
        max_retries=2,
    )

    def invoke(data: dict) -> str:
        human_payload = {
            "question": data.get("question", ""),
            "reference_answer": data.get("reference_answer", ""),
            "required_facts": data.get("required_facts", []),
            "context_text": data.get("context_text", ""),
            "generated_answer": data.get("generated_answer", ""),
            "task": data.get("task", ""),
            "condition": data.get("condition", ""),
        }
        response = llm.invoke([
            SystemMessage(content=SYSTEM),
            HumanMessage(content=json.dumps(human_payload, ensure_ascii=False))
        ])
        return str(response.content)

    return invoke, model_id


def parse_verdict(raw: str) -> dict:
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    data = json.loads(s)
    if not isinstance(data, dict):
        raise ValueError("裁判没有返回 JSON 对象")
    if data.get("correct") not in CORRECT:
        raise ValueError("correct 值无效")
    if data.get("faithfulness") not in FAITH:
        raise ValueError("faithfulness 值无效")
    if data.get("refusal") not in REFUSAL:
        raise ValueError("refusal 值无效")
    if data.get("reference_problem") not in PROBLEMS:
        raise ValueError("reference_problem 值无效")
    if not isinstance(data.get("unsupported_claims"), list):
        raise ValueError("unsupported_claims 必须是列表")
    data["reason"] = str(data.get("reason", ""))[:350]
    data["unsupported_claims"] = [
        str(x)[:200] for x in data["unsupported_claims"][:3]
    ]
    return data


def make_digest(data: dict) -> str:
    payload = json.dumps(
        {key:data.get(key) for key in (
            "question", "reference_answer", "required_facts",
            "context_text", "generated_answer", "task", "condition"
        )}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def run_judge(
    records: list[dict], output: Path,
    invoke: Callable[[dict], str] | None = None,
    judge_model: str | None = None,
    resume: bool = False,
) -> dict:
    if invoke is None:
        invoke, judge_model = model_judge()
    if not judge_model:
        raise ValueError("judge_model 缺失")
    output.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if output.exists() and not resume:
        raise FileExistsError(f"{output} 已存在，换文件名或加 --resume")
    if output.exists():
        for line in output.read_text(encoding="utf-8-sig").splitlines():
            if line.strip():
                row = json.loads(line)
                existing[(row["task"], str(row["id"]), row["condition"])] = row
    stats = {"new_success":0, "new_failed":0, "skipped":0}
    with output.open("a", encoding="utf-8") as f:
        for i, case in enumerate(records, 1):
            key = (
                case.get("task", ""), str(case.get("id", "")),
                case.get("condition", "")
            )
            signature = make_digest(case)
            old = existing.get(key)
            if old:
                if old["input_digest"] != signature or old["judge_model"] != judge_model:
                    raise ValueError(f"不允许混用不同输入/模型继续评分：{key}")
                if old.get("status") == "success":
                    stats["skipped"] += 1
                    continue
            if case.get("status") != "success":
                continue
            t0 = time.perf_counter()
            try:
                if not str(case.get("context_text", "")).strip():
                    # E2E 接口只返回来源 metadata，不能脱离实际正文评价忠实度。
                    raw = invoke(case)
                    verdict = parse_verdict(raw)
                    verdict["faithfulness"] = "uncertain"
                    verdict["reference_problem"] = "insufficient_context"
                else:
                    verdict = parse_verdict(invoke(case))
                error = None
                stats["new_success"] += 1
            except Exception as exc:
                verdict = {}
                error = f"{type(exc).__name__}: {exc}"
                stats["new_failed"] += 1
            row = {
                "task": key[0], "id": key[1], "condition": key[2],
                "question": case.get("question", ""),
                "input_digest": signature,
                "judge_model": judge_model,
                "verdict": verdict,
                "status": "success" if error is None else "failed",
                "error": error,
                "judge_latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(f"[{i}/{len(records)}] {key}: {row['status']}", flush=True)
    return stats


def summarize(path: Path) -> dict:
    latest = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            r = json.loads(line)
            latest[(r["task"], str(r["id"]), r["condition"])] = r
    by_group = defaultdict(list)
    for item in latest.values():
        by_group[f"{item['task']}:{item['condition']}"].append(item)
    report = {
        "notice": (
            "自动 LLM-as-Judge：估计值，不是独立人工真值。"
            "judge_model 和生成模型相同会产生偏差。"
            "uncertain 需单独报告，不可默认为通过。"
        ),
        "summary":{},
        "cases":list(latest.values()),
    }
    for group, samples in sorted(by_group.items()):
        valid = [r["verdict"] for r in samples if r["status"] == "success"]
        answered = [v for v in valid if v.get("correct") in ("yes", "no")]
        faithful = [v for v in valid if v.get("faithfulness") != "uncertain"]
        report["summary"][group] = {
            "total":len(samples),
            "judged_success":len(valid),
            "correct_yes":sum(v["correct"] == "yes" for v in answered),
            "correct_denominator":len(answered),
            "answer_correct_estimate":(
                sum(v["correct"] == "yes" for v in answered) / len(answered)
                if answered else None
            ),
            "faithful_supported":sum(
                v.get("faithfulness") == "supported" for v in faithful
            ),
            "faithfulness_denominator":len(faithful),
            "reference_problems":sum(
                v.get("reference_problem") != "none" for v in valid
            ),
        }
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, nargs="+", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    records = []
    for path in a.input:
        records.extend(load_records(path))
    if a.limit is not None:
        if a.limit < 1:
            raise ValueError("--limit 必须大于 0")
        records = records[:a.limit]
    if a.dry_run:
        print(f"准备评估 {len(records)} 条记录，不调用模型")
        for row in records[:3]:
            print(row.get("task"), row.get("id"), row.get("condition"))
        return
    print(run_judge(records, a.output, resume=a.resume))
    report = summarize(a.output)
    summary_path = a.output.with_name(a.output.stem + "_summary.json")
    summary_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("语义评分汇总：", summary_path)
    for name, item in report["summary"].items():
        print(f"  {name}: {item['correct_yes']}/{item['correct_denominator']} "
              f"（自动裁判估计；非人工真值）")


if __name__ == "__main__":
    main()
