
"""RGB 中文答案评估：第一版确定性参考答案匹配。"""

import argparse
import json
import re
import unicodedata
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_INPUT = (
    ROOT / "eval" / "results"
    / "rgb_generation_0.4.jsonl"
)

DEFAULT_OUTPUT = (
    ROOT / "eval" / "results"
    / "rgb_answer_evaluation.json"
)


def normalize_text(text: str) -> str:
    """统一大小写、全半角和空白格式。"""

    text = unicodedata.normalize("NFKC", text)
    text = text.casefold()

    # 去掉空白和常见 Markdown 标记
    return re.sub(r"[\s*_`]+", "", text)


def match_reference_items(
    generated_answer: str,
    references: str | list,
) -> tuple[bool, list, list]:
    """外层全部命中；嵌套列表内部任意命中。"""

    if isinstance(references, str):
        references = [references]

    if not isinstance(references, list) or not references:
        raise ValueError("参考答案必须是非空列表或字符串")

    answer_text = normalize_text(generated_answer)

    matched = []
    unmatched = []

    for item in references:
        # 字符串代表一个必需答案项
        # 列表代表这一项的多种等价表达
        alternatives = item if isinstance(item, list) else [item]

        if not alternatives or not all(
            isinstance(value, str) and value.strip()
            for value in alternatives
        ):
            raise ValueError(f"无效参考答案项：{item}")

        found = any(
            normalize_text(value) in answer_text
            for value in alternatives
        )

        if found:
            matched.append(item)
        else:
            unmatched.append(item)

    return len(unmatched) == 0, matched, unmatched


def needs_manual_review(answer: str) -> bool:
    """标记可能包含否定、拒答等表达的回答。

    只标记风险，不自动判定错误。
    """

    patterns = (
        r"不是|并非|不等于|并未|"
        r"不知道|无法确定|无法确认|信息不足"
    )

    return bool(re.search(patterns, answer))



def evaluate_answer(case: dict) -> dict:
    """对单条 RGB 生成结果进行初步文本评分。"""

    case_id = case["id"]

    if case.get("status") != "success":
        return {
            "id": case_id,
            "status": "skipped",
            "reason": "LLM 调用失败",
        }

    if case.get("answerable_from_context") is False:
        return {
            "id": case_id,
            "status": "skipped",
            "reason": "需要单独进行拒答评估",
        }

    answer = case.get("generated_answer")

    if not isinstance(answer, str):
        raise ValueError(
            f"样本 {case_id} 的生成答案不是字符串"
        )

    references = case["reference_answer"]

    if not references:
        return {
            "id": case_id,
            "status": "skipped",
            "reason": "没有参考答案",
        }

    passed, matched, unmatched = match_reference_items(
        answer,
        references,
    )

    return {
        "id": case_id,
        "question": case["question"],
        "reference_answer": references,
        "generated_answer": answer,
        "status": "evaluated",
        "surface_match": passed,
        "matched_items": matched,
        "unmatched_items": unmatched,
    }
def match_reference_items(
    generated_answer: str,
    references: str | list,
) -> tuple[bool, list, list]:
    """外层答案全部命中，嵌套列表只需命中其中一个。"""

    if isinstance(references, str):
        references = [references]

    if not isinstance(references, list) or not references:
        raise ValueError("参考答案必须是非空列表或字符串")

    answer_text = normalize_text(generated_answer)

    matched = []
    unmatched = []

    for item in references:
        alternatives = (
            item if isinstance(item, list) else [item]
        )

        if not alternatives or not all(
            isinstance(value, str) and value.strip()
            for value in alternatives
        ):
            raise ValueError(f"无效参考答案项：{item}")

        found = any(
            normalize_text(value) in answer_text
            for value in alternatives
        )

        if found:
            matched.append(item)
        else:
            unmatched.append(item)

    return len(unmatched) == 0, matched, unmatched

def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )

    args = parser.parse_args()

    results = []

    with args.input.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue

            case = json.loads(line)
            results.append(evaluate_answer(case))

    evaluated = [
        row for row in results
        if row["status"] == "evaluated"
    ]

    matched_count = sum(
        row["surface_match"]
        for row in evaluated
    )

    match_rate = (
        matched_count / len(evaluated)
        if evaluated else None
    )

    print("===== RGB Answer Evaluation =====")
    print(f"总样本数：{len(results)}")
    print(f"参与匹配：{len(evaluated)}")
    print(f"匹配成功：{matched_count}")

    if match_rate is not None:
        print(f"初步匹配率：{match_rate:.2%}")
    else:
        print("没有可评估的样本")

    for row in results:
        print(f"\nID：{row['id']}")

        if row["status"] == "skipped":
            print(f"跳过：{row['reason']}")
            continue

        print(f"问题：{row['question']}")
        print(f"初步匹配：{row['surface_match']}")
        print(f"匹配到：{row['matched_items']}")
        print(f"未匹配：{row['unmatched_items']}")

    report = {
        "evaluation_method": "reference_surface_match",
        "note": (
            "该指标仅检查参考答案项的文本覆盖，"
            "不代表 RGB 官方准确率，也不能替代语义评估。"
        ),
        "total_samples": len(results),
        "evaluated_samples": len(evaluated),
        "matched_samples": matched_count,
        "surface_match_rate": match_rate,
        "cases": results,
    }

    args.output.parent.mkdir(
        parents=True, exist_ok=True
    )

    args.output.write_text(
        json.dumps(
            report,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"\n结果已保存：{args.output}")


if __name__ == "__main__":
    main()
