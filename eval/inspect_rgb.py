
"""检查 RGB 中文数据集结构，不调用模型。"""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

DATA_PATH = (
    ROOT / "data" / "benchmarks" / "rgb" / "zh_refine.json"
)


def load_rgb(path: Path) -> list[dict]:
    """逐行读取 RGB 数据集，并检查必要字段。"""

    if not path.is_file():
        raise FileNotFoundError(f"数据集不存在：{path}")

    samples = []
    seen_ids = set()

    with path.open("r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            if not line.strip():
                continue

            try:
                sample = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"第 {line_number} 行不是合法 JSON"
                ) from exc

            required_fields = {
                "id", "query", "answer",
                "positive", "negative",
            }

            missing = required_fields - sample.keys()

            if missing:
                raise ValueError(
                    f"第 {line_number} 行缺少字段：{missing}"
                )

            if not isinstance(sample["query"], str):
                raise TypeError("query 必须是字符串")

            if not isinstance(sample["answer"], (str, list)):
                raise TypeError("answer 类型不正确")

            for field in ("positive", "negative"):
                passages = sample[field]

                if not isinstance(passages, list):
                    raise TypeError(f"{field} 必须是列表")

                if not all(
                    isinstance(text, str)
                    for text in passages
                ):
                    raise TypeError(
                        f"{field} 中存在非字符串段落"
                    )

            sample_id = sample["id"]

            if sample_id in seen_ids:
                raise ValueError(
                    f"出现重复的问题 ID：{sample_id}"
                )

            seen_ids.add(sample_id)
            samples.append(sample)

    if not samples:
        raise ValueError("数据集为空")

    return samples


def main():
    samples = load_rgb(DATA_PATH)

    print("=" * 50)
    print("RGB 中文数据集检查")
    print("=" * 50)

    print(f"问题数量：{len(samples)}")

    positive_counts = [
        len(sample["positive"])
        for sample in samples
    ]

    negative_counts = [
        len(sample["negative"])
        for sample in samples
    ]

    print(
        "平均正例段落数：",
        round(sum(positive_counts) / len(samples), 2),
    )

    print(
        "平均负例段落数：",
        round(sum(negative_counts) / len(samples), 2),
    )

    print("\n===== 前 3 道问题 =====")

    for sample in samples[:3]:
        print(f"\nID：{sample['id']}")
        print(f"问题：{sample['query']}")
        print(f"参考答案：{sample['answer']}")
        print(f"正例数量：{len(sample['positive'])}")
        print(f"负例数量：{len(sample['negative'])}")

        if sample["positive"]:
            preview = sample["positive"][0][:120]
            print(f"第一段正例：{preview}...")

        if sample["negative"]:
            preview = sample["negative"][0][:120]
            print(f"第一段负例：{preview}...")


if __name__ == "__main__":
    main()