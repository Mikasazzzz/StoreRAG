
"""RGB 中文集上下文构造器：支持多噪声组公平对比。"""

import argparse
import json
import math
import random
from pathlib import Path

from eval.inspect_rgb import load_rgb


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DATA = (
    ROOT / "data" / "benchmarks" / "rgb" / "zh_refine.json"
)

DEFAULT_OUTPUT = (
    ROOT / "eval" / "results" / "rgb_context_0.4.jsonl"
)


def select_common_samples(
    samples: list[dict],
    passage_num: int,
    noise_rates: list[float],
    limit: int,
) -> list[dict]:
    """筛选能够参加所有噪声组的相同问题。"""

    required_positive = max(
        passage_num - math.ceil(passage_num * rate)
        for rate in noise_rates
    )

    required_negative = max(
        math.ceil(passage_num * rate)
        for rate in noise_rates
    )

    eligible = [
        sample
        for sample in samples
        if len(sample["positive"]) >= required_positive
        and len(sample["negative"]) >= required_negative
    ]

    print("===== Common Sample Selection =====")
    print(f"原始问题数：{len(samples)}")
    print(f"要求正例至少：{required_positive}")
    print(f"要求负例至少：{required_negative}")
    print(f"符合条件的问题数：{len(eligible)}")

    if len(eligible) < limit:
        raise ValueError(
            f"符合条件的问题只有 {len(eligible)} 道，"
            f"不足以满足目标 {limit} 道。"
        )

    selected = eligible[:limit]

    print(f"最终选取：{len(selected)} 道")
    print("选取的 ID：", [s["id"] for s in selected])

    return selected


def build_context(
    sample: dict,
    passage_num: int = 5,
    noise_rate: float = 0.4,
    seed: int = 42,
) -> dict:
    """构造一条 RGB 测试上下文。"""

    if passage_num < 1:
        raise ValueError("passage_num 必须大于 0")

    if not 0 <= noise_rate <= 1:
        raise ValueError("noise_rate 必须在 0 到 1 之间")

    negative_num = math.ceil(
        passage_num * noise_rate
    )
    positive_num = passage_num - negative_num

    positives = sample["positive"]
    negatives = sample["negative"]

    if len(positives) < positive_num:
        raise ValueError(
            f"样本 {sample['id']} 正例不足"
        )

    if len(negatives) < negative_num:
        raise ValueError(
            f"样本 {sample['id']} 负例不足"
        )

    passages = []

    for index, text in enumerate(
        positives[:positive_num]
    ):
        passages.append({
            "text": text,
            "source": "positive",
            "source_index": index,
        })

    for index, text in enumerate(
        negatives[:negative_num]
    ):
        passages.append({
            "text": text,
            "source": "negative",
            "source_index": index,
        })

    # 每道题使用独立且固定的随机种子
    rng = random.Random(
        f"{seed}:{sample['id']}"
    )
    rng.shuffle(passages)

    context_text = "\n\n".join(
        f"[文档{i}]\n{item['text']}"
        for i, item in enumerate(passages, start=1)
    )

    return {
        "id": sample["id"],
        "query": sample["query"],
        "reference_answer": sample["answer"],
        "passage_num": passage_num,
        "noise_rate": noise_rate,
        "positive_count": positive_num,
        "negative_count": negative_num,
        "answerable_from_context": positive_num > 0,
        "seed": seed,
        "passages": passages,
        "context_text": context_text,
    }


def parse_noise_rates(value: str) -> list[float]:
    rates = [float(x) for x in value.split(",")]

    if not rates or any(
        rate < 0 or rate > 1
        for rate in rates
    ):
        raise argparse.ArgumentTypeError(
            "噪声比例必须在 0 到 1 之间"
        )

    return rates


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )

    parser.add_argument(
        "--passage-num",
        type=int,
        default=5,
    )

    parser.add_argument(
        "--noise-rate",
        type=float,
        default=0.4,
    )

    parser.add_argument(
        "--common-noise-rates",
        type=parse_noise_rates,
        default=[0.0, 0.4, 0.8],
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=42,
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=20,
    )

    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit 必须大于 0")

    if args.passage_num < 1:
        parser.error("--passage-num 必须大于 0")

    if not 0 <= args.noise_rate <= 1:
        parser.error("--noise-rate 必须在 0 到 1 之间")

    if args.noise_rate not in args.common_noise_rates:
        parser.error(
            "--noise-rate 必须包含在 --common-noise-rates 中"
        )

    samples = load_rgb(args.data)

    # 所有噪声组共用同一批问题
    selected = select_common_samples(
        samples=samples,
        passage_num=args.passage_num,
        noise_rates=args.common_noise_rates,
        limit=args.limit,
    )

    results = []

    for sample in selected:
        result = build_context(
            sample=sample,
            passage_num=args.passage_num,
            noise_rate=args.noise_rate,
            seed=args.seed,
        )

        results.append(result)

    args.output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with args.output.open(
        "w",
        encoding="utf-8",
    ) as f:
        for result in results:
            f.write(
                json.dumps(
                    result,
                    ensure_ascii=False,
                ) + "\n"
            )

    print("\n===== Context Builder Summary =====")
    print(f"样本数：{len(results)}")
    print(f"噪声比例：{args.noise_rate}")
    print(f"每题段落数：{args.passage_num}")
    print(f"随机种子：{args.seed}")
    print(f"正例数量：{results[0]['positive_count']}")
    print(f"负例数量：{results[0]['negative_count']}")
    print(f"保存位置：{args.output}")


if __name__ == "__main__":
    main()
